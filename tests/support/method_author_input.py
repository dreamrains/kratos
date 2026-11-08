"""Explicit author setup for legacy display-only method-template units.

These inputs confer no semantic, execution, confirmation or publication power.
Current routing and original-request coverage need normal-entry witnesses.
"""
from data_agent.agent.intent import TurnIntent


def method_author_input(*, has_data):
    return TurnIntent(
        intent_type='directed_analysis' if has_data else 'data_requirement',
        clarity='clear', data_state='data_loaded' if has_data else 'no_data',
        analysis_stage='execute' if has_data else 'scope',
        recommended_action='run_analysis' if has_data else 'request_data',
        execution_readiness='ready' if has_data else 'missing_data',
    )
