"""Live scope probe: this session's granted sources, checked by the scope owner.

The retired independent authorization call answered "may this request read this
source?". That decision now belongs to the host grant and the Workspace scope
guard, so tests that used to probe the authorization answer probe the real
dataset boundary instead.
"""


def require_session_scope(loop, name, arguments):
    """Raise the scope owner's ContractError unless this call reads inside the grant."""
    from data_agent.agent.execution_scope import ensure_tool_allowed_for_scope
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.tools.registry import registry

    # Probe only: a probe that grants sources would re-admit the very dataset under test.
    scope = loop.context.workspace_scope
    result = ensure_tool_allowed_for_scope(
        registry, scope, name, dict(arguments), frozenset(loop.context.workspace.list_datasets()))
    if not result.allowed:
        raise ContractError(result.error_type or 'tool_scope', result.message,
                            fault_scope='call', recoverability='correct_proposal')
