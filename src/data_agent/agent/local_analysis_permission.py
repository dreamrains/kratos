"""Host permission for bounded analysis of this request's verified uploads."""
from .publication.contracts import ContractError
from .request_language import keyword_group_state


LOCAL_TOOLS = frozenset({
    'tool_search', 'ask_user_question', 'start_analysis', 'describe_dataset',
    'preview_data', 'compare_periods', 'curve_fitting', 'create_chart',
})


def bind_analysis_sources(loop, uploads, text):
    from .intent import _EXECUTION_REQUEST_MARKERS

    # These signals only select the bounded path. Authority comes from the
    # actual upload, exact current object and the individual action below.
    text = text.casefold()
    read_requests = _EXECUTION_REQUEST_MARKERS + ('请比较', '请分别比较', '请统计', '帮我统计')
    if keyword_group_state(text, read_requests) != 'affirmative':
        return {}
    if any(term in text for term in ('不使用数据', '不读取附件', '不要读取', 'do not use the data', 'without using the data')):
        return {}
    if not uploads:
        return {}
    workspace = loop.context.workspace
    sources = workspace._publication_source_identities()
    bound = {}
    for upload in uploads:
        name = upload['dataset']
        identity = sources.get(name)
        origins = (identity or {}).get('source_origins', [])
        if (not identity or workspace.get_metadata(name, '_upload_id') != upload['upload_id']
                or workspace.get_metadata(name, '_source_sha256') != upload['sha256']
                or len(origins) != 1 or origins[0].get('kind') != 'uploaded_file'
                or origins[0].get('file_sha256') != upload['sha256']
                or origins[0].get('session_id') != loop.session_id):
            return {}
        bound[name] = identity
    return bound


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


def local_action_allowed(name, args, sources, *, receipts=()):
    """Check the precise read shape, before the original field/method guards."""
    if not sources or name not in LOCAL_TOOLS or not isinstance(args, dict):
        return False
    if name in {'tool_search', 'ask_user_question'}:
        return True  # The owners still constrain metadata access and confirmation.
    if name == 'start_analysis':
        selected = args.get('datasets')
        return (isinstance(selected, list) and bool(selected)
                and all(isinstance(item, str) and item in sources for item in selected))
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
                name in sources and identity == sources[name] and data in ('', name)
                for name, identity in identities.items())
        return isinstance(data, str) and data in sources
    if not isinstance(args.get('name'), str) or args['name'] not in sources:
        return False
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
