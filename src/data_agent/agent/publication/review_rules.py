"""Reference the actual tools' necessary method conditions."""

from .contracts import ContractError, digest, encode




def rule_catalog():
    from data_agent.tools.eda import review_method_preconditions
    rules={}
    for name, condition in review_method_preconditions().items():
        rules[name]={'kind':'method_condition',**condition,
            'definition_sha256':digest(encode(condition)),
            'authority':'necessary_method_condition_only; not permission, sufficiency or reliability'}
    return rules


def verify_rule_literal(rule, atom):
    """A rule's actual declared unit can format that rule, never source data."""
    from decimal import Decimal
    from .numeric_literals import literal_value_for_unit
    value = literal_value_for_unit(atom, rule['unit'])
    if value != Decimal(str(rule['value'])):
        raise ContractError('audit_threshold_origin', '字面数量与原规范精确值不一致。')
    return True
