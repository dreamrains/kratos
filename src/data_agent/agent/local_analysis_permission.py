"""Mechanical producer-scope checks: real unit columns, current sources and formula currency."""
from data_agent.agent.publication.contracts import ContractError
from data_agent.agent.request_context import current_request_root


def require_current_formula_source(loop, frame, dataset):
    """A formula must use this response's source after any proposed reload."""
    frame.validate(loop)
    for call in frame.proposed_actions:
        if call["name"] != "reload_data" or call["arguments"].get("name", "main") != dataset:
            continue
        state = loop.context.analysis_state
        root = current_request_root(state, loop.messages)
        if not any(receipt.get("tool_name") == "reload_data" and receipt.get("tool_call_id") == call["id"]
                   and root and receipt.get("request_requirement_id") == root["id"]
                   and loop.context.workspace._receipt_identity_matches(dataset, receipt.get("data_identities", {}).get(dataset))
                   for receipt in state.tool_receipts):
            raise ContractError("source_replacement_pending", "本次实际换源尚未成功，不能确认旧对象上的公式。",
                                fault_scope="call", recoverability="correct_proposal")


def current_analysis_sources(loop, bound):
    """Compare the original host binding without consulting model visibility."""
    workspace = loop.context.workspace
    current = {}
    for name, original in bound.items():
        identity = workspace._publication_data_identity(name)
        # An upload's pre-ingestion binding contains its exact physical origin;
        # the successful loader supplies the complete current dataset identity.
        if (identity and (original == identity or set(original) == {'source_origins'}
                and original['source_origins'] == identity.get('source_origins'))
                and workspace._receipt_identity_matches(name, identity)):
            current[name] = identity
    return current


def _text_unit_columns(loop, name):
    from pandas.api.types import is_string_dtype
    schema = loop.context.workspace._native_input_schema(name) or {}
    return {column for column, dtype in schema.items() if is_string_dtype(dtype) or dtype == 'category'}


def project_analysis_tools(loop, tools, sources):
    """Show one canonical proposal shape while preserving native tool contracts."""
    current = current_analysis_sources(loop, sources)
    unit_columns = sorted({col for name in current for col in _text_unit_columns(loop, name)})
    for tool in tools:
        parameters = tool['parameters']['properties']
        if tool['name'] not in {'describe_dataset', 'compare_periods'}:
            continue
        if tool['name'] == 'compare_periods':
            parameters['metrics'].update(type='array',
                description='实际 JSON 数组。原列用名称，窗口比率用 {name,formula} 节点。')
            parameters['metric_formulas']['description'] = '可选独立比率定义，别名仍须选入 metrics 数组。'
        if unit_columns:
            units = parameters['source_unit_columns']
            if 'anyOf' in units:
                units = next(branch for branch in units['anyOf'] if branch.get('type')=='object')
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

