"""Request-local rule origins, not business confirmations or a fact store."""
from copy import deepcopy
import re

from .contracts import ContractError, digest, encode


def validate_rule_context(context):
    if not context:
        return {}
    if set(context) != {'prompt', 'layers', 'sha256'} or context['sha256'] != digest(encode(context['layers'])):
        raise ContractError('audit_rule_identity', '生效规则快照身份不一致。')
    for layer in context['layers']:
        if (set(layer) != {'scope', 'source', 'text', 'sha256'}
                or layer['scope'] not in {'global', 'object', 'session'}
                or layer['sha256'] != digest(layer['text'])):
            raise ContractError('audit_rule_identity', '规则层内容与实际原始来源不一致。')
    merged='\n---\n'.join(layer['text'] for layer in context['layers'] if layer['text'].strip())
    expected='<project_rules>\n'+merged+'\n</project_rules>' if merged.strip() else '(无项目规则)'
    if context['prompt'] != expected:
        raise ContractError('audit_rule_identity', '审核规则不是主请求实际使用的合并内容。')
    return deepcopy(context)


def rule_catalog(request):
    from data_agent.tools.eda import review_method_preconditions
    context=validate_rule_context(request.get('rule_context', {}))
    rules={}
    for layer in context.get('layers', []):
        matches=list(re.finditer(r'(?m)^- 显著性阈值:\s*(0(?:\.\d+)?|1(?:\.0+)?)\s*$',layer['text']))
        if matches:
            match=matches[-1]
            rules['project_alpha']={'kind':'project_rule','value':float(match.group(1)),
                'unit':'alpha','source':deepcopy(layer),'source_span':{'start':match.start(),'end':match.end()},
                'authority':'project_statistical_convention_only'}
    for name, condition in review_method_preconditions().items():
        rules[name]={'kind':'method_condition',**condition,
            'definition_sha256':digest(encode(condition)),
            'authority':'necessary_method_condition_only; not permission, sufficiency or reliability'}
    return rules


def resolve_rule_origin(request, basis, threshold):
    rule=rule_catalog(request).get(basis['ref'])
    values=threshold.get('value')
    if (rule is None or rule['kind']!=basis['kind'] or values!=rule['value']
            or threshold.get('unit')!=rule['unit']):
        raise ContractError('audit_threshold_origin','量化规范或方法必要条件与实际目录不一致。')
    return {'rule_id':basis['ref'],'rule':deepcopy(rule),
        'authority':rule['authority'],'rule_sha256':digest(encode(rule))}


def verify_rule_literal(rule, atom):
    """A rule's actual declared unit can format that rule, never source data."""
    from decimal import Decimal
    from .numeric_literals import literal_value_for_unit
    value = literal_value_for_unit(atom, rule['unit'])
    if value != Decimal(str(rule['value'])):
        raise ContractError('audit_threshold_origin', '字面数量与原规范精确值不一致。')
    return True
