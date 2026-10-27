"""Sealed product view carried by the original successful tool receipt.

Only contracts whose verification can be reused without losing proof are
sealed. Other native families use the existing original verifier on read;
available products never require a mandatory-delivery or accepted-body label.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

from .contracts import ContractError, digest, encode

CONTRACT = "receipt_products.v2"
SEALABLE_TOOLS = frozenset({"describe_dataset"})


def public_product_contracts(names=None):
    """Producer meanings are independent of the early sealing optimization."""
    from data_agent.tools.registry import registry
    return [{"method_ref": name, "early_sealable": name in SEALABLE_TOOLS,
             **({"tool_parameters": registry.get(name).argument_schema()} if names is not None else {}),
             **{key: deepcopy(contract[key]) for key in ("kinds", "statistics", "parameters", "business_parameters", "dataset_count", "quantities") if key in contract}}
            for name in sorted(registry.tool_names)
            if (tool := registry.get(name)) is not None and tool.capability is not None
            and (contract := tool.capability.output_contract) and (names is None or name in names)]


def _implementation():
    # Changing a verifier invalidates reuse; no model-provided verified label.
    return digest("".join(hashlib.sha256(Path(__file__).with_name(n).read_bytes()).hexdigest()
                          for n in ("native.py", "facts.py", "source_units.py", "products.py")))


def seal_products(loop, receipt):
    if receipt.get("tool_name") not in SEALABLE_TOOLS or not receipt.get("required_delivery_ids"):
        return False
    from .native import resolve_native_products
    from .source_units import source_unit_binding
    from data_agent.tools._utils import persist_detail
    claims, gaps = resolve_native_products(session_id=loop.session_id, receipt_id=receipt['id'])
    if not claims and not gaps:
        return False
    payload = {'schema': CONTRACT, 'implementation': _implementation(), 'session_id': loop.session_id,
        'receipt': deepcopy(receipt), 'claims': claims, 'gaps': gaps,
        'source_unit_binding': source_unit_binding(loop.context.analysis_state, receipt)}
    path = persist_detail(loop.session_id, "receipt_" + receipt["id"], payload)
    receipt["product_ref"] = {"path": "tool_outputs/" + path.name,
        "sha256": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()}
    return True


def read_products(state, receipt):
    """Check original bytes, ownership, current source and verifier; never execute."""
    from data_agent.config import get_config
    from data_agent.session.workspace import persisted_receipt_identity_matches
    ref = receipt.get("product_ref")
    if sum(r.get("id") == receipt.get("id") for r in state.tool_receipts) != 1:
        raise ContractError("product_receipt_identity", "当前产品必须属于唯一原工具回执。")
    if not ref:
        from .native import resolve_native_products
        from data_agent.agent.context import AgentContext, get_current_context, use_agent_context
        current = get_current_context()
        if current is not None and current.session_id == state.session_id:
            return resolve_native_products(session_id=state.session_id,receipt_id=receipt['id'],result_paths=())
        # A cold Workbench read has no live turn. Rehydrate only this receipt's
        # owned persisted inputs into an isolated existing context, then use the
        # same verifier. No tools, task changes, saves or additional grants.
        context = AgentContext(session_id=state.session_id, project_name=state.project_name,
                               analysis_state=deepcopy(state), mcp_visible=False)
        with use_agent_context(context):
            for name, identity in receipt.get('data_identities', {}).items():
                if (not context.workspace._restore_persisted_snapshot(name)
                        or not context.workspace._receipt_identity_matches(name, identity)):
                    raise ContractError('product_source_stale', '原计算来源版本或原件不可核，不能冷读为当前产品。')
            return resolve_native_products(session_id=state.session_id,receipt_id=receipt['id'],result_paths=())
    root = (get_config().sessions_resolved / state.session_id).resolve()
    path = (root / ref["path"]).resolve()
    if not path.is_relative_to(root / "tool_outputs") or not path.is_file() or path.stat().st_size > 8_000_000:
        raise ContractError("product_original", "当前产品原回执文件不可核。")
    raw = path.read_bytes()
    if "sha256:" + hashlib.sha256(raw).hexdigest() != ref["sha256"]:
        raise ContractError("product_digest", "当前产品原回执摘要不一致。")
    sealed = json.loads(raw)
    original = {k: v for k, v in receipt.items() if k != "product_ref"}
    if (sealed.get("schema") != CONTRACT or sealed.get("session_id") != state.session_id
            or sealed.get("receipt") != original or sealed.get("implementation") != _implementation()):
        raise ContractError("product_contract", "原回执、归属或核验合同变化。")
    from .facts import artifact_identity_matches
    if not artifact_identity_matches(state.session_id, {"session_id": state.session_id, **receipt["detail_ref"]}):
        raise ContractError("product_result_original", "原计算结果字节不可核。")
    if not receipt.get("data_identities") or any(not persisted_receipt_identity_matches(state.session_id, n, identity)
                                                for n, identity in receipt["data_identities"].items()):
        raise ContractError("product_source_stale", "原计算来源版本或权限已变化。")
    from .source_units import source_unit_binding
    if sealed['source_unit_binding'] != source_unit_binding(state, receipt):
        raise ContractError('product_unit_binding', '原单位声明或其业务归属已变化，不能复用旧产品。')
    return deepcopy(sealed["claims"]), deepcopy(sealed["gaps"])


def current_results(state):
    if state is None:
        return []
    from .deliveries import project_deliveries
    from .renderer import claim_text
    groups = []
    from .runtime import read_answer
    accepted_claims = set()
    for reference in state.accepted_answers:
        try:
            answer = read_answer(state.session_id, reference)
            accepted_claims.update(t["ref"] for t in answer["render_trace"]
                                   if t.get("kind") == "claim" and t.get("disposition") == "accepted")
        except (ValueError, OSError, KeyError, TypeError):
            pass
    active = {r['id'] for r in state.answer_requirements if r.get('lifecycle_status') == 'active'}
    for receipt in state.tool_receipts:
        from .native import RESULT_FIELDS
        if (not receipt.get('product_ref') and receipt.get('tool_name') not in set(RESULT_FIELDS) | {'compare_periods','describe_dataset'}):
            continue
        if not active.intersection(receipt.get('requirement_ids', [])):
            continue
        from .requirements import business_receipt_current
        if not business_receipt_current(state, receipt):
            continue
        try:
            claims, gaps = read_products(state, receipt)
            visible = [c for c in claims if c['id'] not in accepted_claims]
            if not visible and not gaps:
                continue
            from .renderer import verified_limit_text
            limits = [verified_limit_text(g['public_context']) for g in gaps if g.get('public_context')]
            groups.append({'id': receipt['id'], 'status': 'partial' if gaps else 'ready', 'receipt_id': receipt['id'],
                'delivery_ids': [], 'label': ('已核计算与范围缺口；原请求完成另行裁决' if gaps
                                            else '已核计算产品；原请求完成另行裁决'),
                'rendered_content': '\n\n'.join([*(claim_text(c) for c in visible), *limits]),
                'view_digest': digest(encode({'claims': visible, 'gaps': gaps}))})
        except (ValueError, OSError, KeyError, TypeError) as exc:
            groups.append({'id': receipt['id'], 'status': 'stale' if getattr(exc, 'code', '') == 'product_source_stale' else 'unavailable',
                'label': '当前计算产品不可用', 'rendered_content': '', 'code': getattr(exc, 'code', 'product_unavailable')})
    return groups
