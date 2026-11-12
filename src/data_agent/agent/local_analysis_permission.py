"""Host permission for bounded analysis of this request's verified uploads."""
import re

from .publication.contracts import ContractError
from .request_language import keyword_group_state


LOCAL_TOOLS = frozenset({
    'tool_search', 'ask_user_question', 'start_analysis', 'describe_dataset',
    'preview_data', 'compare_periods', 'curve_fitting', 'create_chart',
})


def _request_operands(text, uploads, existing_sources):
    from .intent import _EXECUTION_REQUEST_MARKERS

    read_requests = _EXECUTION_REQUEST_MARKERS + ('请比较', '请分别比较', '请统计', '帮我统计')
    filenames = {u['filename'] for u in uploads}
    # The Web composer also renders the attachment list into the canonical
    # message. A ticket caption is intake metadata, never an action operand.
    captions = {'分析文件: ' + name for name in filenames}
    body = '\n'.join(line for line in text.splitlines() if line.strip() not in captions).casefold()
    if len(filenames) != len(uploads) or keyword_group_state(body, read_requests) != 'affirmative':
        return {}
    if any(term in body for term in ('不使用数据', '不读取附件', '不要读取', 'do not use the data', 'without using the data')):
        return {}

    # Bind the literal object of an execution imperative. A filename in
    # another clause, or merely in the upload list, is not that object.
    selected = {}
    imperative = '|'.join(map(re.escape, sorted(read_requests, key=len, reverse=True)))
    for clause in re.split(r'[。！？；;，,\n]', body):
        if keyword_group_state(clause, read_requests) != 'affirmative':
            continue
        for upload in uploads:
            filename = re.escape(upload['filename'].casefold())
            operand = (r'^\s*(?:另(?:外)?\s*)?(?:' + imperative + r')\s*(?:本轮(?:独立)?附件|(?:本轮|新|当前)上传的|this attachment\s+)?'
                       r'\s*[`“「"]?' + filename + r'[`”」"]?(?=\s|的|[，,。]|$)')
            if match := re.search(operand, clause):
                tail = clause[match.end():].strip()
                measurement = _literal_measurement(tail)
                if measurement is None and tail and not re.search(r'分析|analy[sz]e', match[0]):
                    continue  # An unparsed narrow request needs independent C14.
                binding = selected.setdefault(upload['dataset'], {'filename':upload['filename'], 'measurements':[]})
                if measurement is not None and measurement not in binding['measurements']:
                    binding['measurements'].append(measurement)
    if selected:
        return selected

    # A sole intake source/set supplies the implicit object of a first data
    # request. A separately named file or another available source cannot
    # acquire permission from that implicit binding.
    if existing_sources or any(name.casefold() in body for name in filenames):
        return {}
    if len(uploads) > 1 and not re.search(
            r'全部(?:当前)?(?:上传的)?(?:附件|来源|数据集)|\ball (?:attached |uploaded )?(?:files|sources|datasets)\b', body):
        return {}
    return {u['dataset']:{'filename':u['filename'], 'measurements':[]} for u in uploads}


def _literal_measurement(text):
    operand = text.removeprefix('的').strip()
    if operand in {'记录数','行数','row count','record count'}:
        return {'quantity':'rows', 'metrics':[]}
    # A verified field literal plus a known whole-source aggregate. More
    # complex expressions, limits or conditions remain on the C14 route.
    if match := re.fullmatch(r'(?:[`“"])?([^\s`“”"]+)(?:[`”"])?\s*(?:的\s*)?(?:合计|总额|求和)', operand):
        return {'quantity':'sum', 'metrics':[match[1]]}
    return None


def bind_analysis_sources(loop, uploads, text):
    workspace = loop.context.workspace
    sources = workspace._publication_source_identities()
    intake = {u['dataset'] for u in uploads}
    intake |= {name + '__raw' for name in intake}
    selected = _request_operands(text, uploads, sources.keys() - intake)
    bound = {}
    for upload in uploads:
        name = upload['dataset']
        if name not in selected:
            continue
        identity = sources.get(name)
        origins = (identity or {}).get('source_origins', [])
        if (not identity or workspace.get_metadata(name, '_upload_id') != upload['upload_id']
                or workspace.get_metadata(name, '_source_sha256') != upload['sha256']
                or len(origins) != 1 or origins[0].get('kind') != 'uploaded_file'
                or origins[0].get('file_sha256') != upload['sha256']
                or origins[0].get('session_id') != loop.session_id):
            return {}, {}
        columns = workspace._native_input_schema(name) or {}
        for measurement in selected[name]['measurements']:
            for index, metric in enumerate(measurement['metrics']):
                exact = [column for column in columns if column.casefold()==metric.casefold()]
                if len(exact)==1:
                    measurement['metrics'][index] = exact[0]
        bound[name] = identity
    return bound, selected


def bound_analysis_sources(root):
    # Legacy attachment-only grants cannot authorize a live action.
    if not root or root.get('local_analysis_binding_version') != 2:
        return {}
    sources = root.get('local_analysis_sources', {})
    return sources if sources.keys() == root['local_analysis_binding'].keys() else {}


def settle_analysis_obligations(root, receipts, products):
    """Project the original binding onto verified products of this request."""
    bound = bound_analysis_sources(root)
    current = {r['id']:r for r in receipts if r.get('request_requirement_id') == root['id']}
    by_source = {name:[] for name in bound}
    for row in products:
        if (not row['receipt_ids'] or not all(rid in current for rid in row['receipt_ids'])
                or row['kind'] in {'hypothesis', 'operation'}):
            continue
        for name, identity in row['data_identities'].items():
            if name in bound and bound[name] == identity and any(
                    current[rid].get('data_identities', {}).get(name) == identity for rid in row['receipt_ids']):
                by_source[name].append(row)
    missing, required = [], []
    for name, candidates in by_source.items():
        binding = root['local_analysis_binding'][name]
        for measure in binding['measurements']:
            match = next((row for row in candidates if row['kind']=='measurement'
                          and row['quantity']==measure['quantity'] and row['metrics']==measure['metrics']
                          and not row['parameters']), None)
            if match:
                required.extend(match['claim_ids'])
            else:
                label = '记录数' if measure['quantity']=='rows' else '、'.join(measure['metrics'])+' 合计'
                missing.append(binding['filename']+' 的 '+label)
        if not binding['measurements'] and not candidates:
            missing.append(binding['filename'])
    return missing, list(dict.fromkeys(required))


def current_analysis_sources(loop, bound):
    """Compare the original host binding without consulting model visibility."""
    workspace = loop.context.workspace
    return {name: identity for name, identity in bound.items()
            if workspace._receipt_identity_matches(name, identity)}


def _text_unit_columns(loop, name):
    from pandas.api.types import is_string_dtype
    schema = loop.context.workspace._native_input_schema(name) or {}
    return {column for column, dtype in schema.items() if is_string_dtype(dtype) or dtype == 'category'}


def project_analysis_tools(loop, tools, sources):
    """Show one canonical proposal shape while preserving native tool contracts."""
    current = current_analysis_sources(loop, sources)
    unit_columns = sorted({col for name in current for col in _text_unit_columns(loop, name)})
    if not current:
        tools[:] = [tool for tool in tools if tool['name'] != 'start_analysis']
    for tool in tools:
        parameters = tool['parameters']['properties']
        if tool['name'] == 'start_analysis':
            parameters['datasets']['items']['enum'] = sorted(current)
            parameters['datasets']['description'] = '只选择本轮验票绑定的当前分析数据集。原始血缘对象不属于可选业务来源。'
        if tool['name'] not in {'describe_dataset', 'compare_periods'}:
            continue
        if tool['name'] == 'compare_periods':
            parameters['metrics'].update(type='array',
                description='实际 JSON 数组。原列用名称，窗口比率用 {name,formula} 节点。')
            parameters['metric_formulas']['description'] = '可选独立比率定义，别名仍须选入 metrics 数组。'
        if unit_columns:
            units = parameters['source_unit_columns']
            units['description'] = ('只有明确知道实际文本列承载所选指标的单位时才填写。'
                                    '不能把数值列或普通维度当单位，未声明单位就省略本项。')
            units['additionalProperties']['enum'] = unit_columns
        else:
            parameters.pop('source_unit_columns', None)


def check_unit_proposal(loop, name, arguments):
    if name not in {'describe_dataset', 'compare_periods'} or not arguments.get('source_unit_columns'):
        return
    mapping = arguments['source_unit_columns']
    choices = _text_unit_columns(loop, arguments['name'])
    if not isinstance(mapping, dict) or any(not isinstance(col, str) or col not in choices for col in mapping.values()):
        raise ContractError('source_unit_column_type',
            '源单位必须来自当前真实文本列。单位未声明时省略 source_unit_columns。',
            path=['source_unit_columns'], fault_scope='call', recoverability='correct_proposal')


def local_action_allowed(name, args, sources, *, bindings, receipts=()):
    """Check the precise read shape, before the original field/method guards."""
    if not sources or name not in LOCAL_TOOLS or not isinstance(args, dict):
        return False
    if name in {'tool_search', 'ask_user_question'}:
        return True  # The owners still constrain metadata access and confirmation.
    if name == 'start_analysis':
        selected = args.get('datasets')
        return (isinstance(selected, list) and bool(selected)
                and all(isinstance(item, str) and item in sources for item in selected))
    exact_sources = {dataset for dataset, binding in bindings.items() if binding.get('measurements')}
    if name == 'create_chart':
        if args.get('data_json'):
            return False
        data, result_ref = args.get('data', ''), args.get('result_ref', '')
        if result_ref:
            if not isinstance(result_ref, str):
                return False
            path = result_ref.replace('\\', '/')
            matches = [receipt for receipt in receipts
                       if str((receipt.get('detail_ref') or {}).get('path', '')).replace('\\', '/') == path]
            if len(matches) != 1:
                return False
            identities = matches[0].get('data_identities', {})
            return len(identities) == 1 and all(
                name in sources and name not in exact_sources and identity == sources[name] and data in ('', name)
                for name, identity in identities.items())
        return isinstance(data, str) and data in sources and data not in exact_sources
    if not isinstance(args.get('name'), str) or args['name'] not in sources:
        return False
    if args['name'] in exact_sources:
        measures = bindings[args['name']]['measurements']
        sums = {metric for measure in measures if measure['quantity']=='sum' for metric in measure['metrics']}
        requested = args.get('sum_columns') or []
        count = args.get('record_count') is True
        return (name == 'describe_dataset' and isinstance(requested, list)
                and all(isinstance(metric, str) and metric in sums for metric in requested)
                and (not count or any(m['quantity']=='rows' for m in measures)) and bool(count or requested))
    if name == 'describe_dataset':
        return isinstance(args.get('sum_columns'), list) or (
            args.get('record_count') is True and args.get('sum_columns') is None)
    if name == 'compare_periods':
        return (isinstance(args.get('metrics'), list)
                and all(args.get(key) for key in ('date_col', 'metrics', 'period_a', 'period_b')))
    if name == 'curve_fitting':
        return bool(args.get('series_columns') or args.get('x_col') and args.get('y_col'))
    return True


def deny_action():
    raise ContractError('execution_not_authorized',
        '该工具及其实际来源或参数没有本次独立执行许可。',
        fault_scope='call', recoverability='correct_proposal')
