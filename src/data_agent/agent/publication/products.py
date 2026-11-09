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
SEALABLE_TOOLS = frozenset({"describe_dataset", "compare_periods"})


def complete_product_groups(claims):
    """Producer-defined complete objects, using exact receipt/path identity.

    These are choices in the existing product slots, not new author syntax or
    permission. Callers intersect every member with the current eligible set.
    Scalar references remain available for focused explanation or narrow scope.
    """
    receipts = {}
    for claim in claims:
        basis = claim.get('basis_refs', ())
        if len(basis) == 1:
            proof = basis[0]
            key = encode({k: v for k, v in proof.items() if k != 'result_path'})
            receipts.setdefault(key, []).append(claim)
    groups = {}
    for rows in receipts.values():
        paths = {tuple(c['basis_refs'][0]['result_path']): c for c in rows}
        for path, anchor in paths.items():
            tool = anchor.get('target', {}).get('tool')
            if tool == 'compare_periods' and path in {('metrics',), ('comparisons',)}:
                # The canonical complete comparison already renders both
                # windows, deltas, percentages and record/calendar coverage.
                groups[anchor['id']] = [anchor['id']]
            elif tool == 'curve_fitting' and path == ('points',):
                members = [('points',), ('fits',), ('scenarios',), ('sensitivity',), ('effective_n',)]
                groups[anchor['id']] = [paths[p]['id'] for p in members if p in paths]
    return groups


def public_product_contracts(names=None):
    """Describe produced values. Actual tool parameters are offered by the SDK."""
    from data_agent.tools.registry import registry
    return [{"method_ref": name, "early_sealable": name in SEALABLE_TOOLS,
             **{key: deepcopy(contract[key]) for key in ("kinds", "statistics", "parameters", "business_parameters", "dataset_count", "quantities") if key in contract}}
            for name in sorted(registry.tool_names)
            if (tool := registry.get(name)) is not None and tool.capability is not None
            and (contract := tool.capability.output_contract) and (names is None or name in names)]


def _implementation():
    # Changing a verifier invalidates reuse; no model-provided verified label.
    package = Path(__file__).parents[2]
    files = [Path(__file__).with_name(n) for n in
             ("native.py", "facts.py", "source_units.py", "products.py")]
    files += [package / n for n in ("session/workspace.py", "tools/eda.py",
                                   "tools/data_understand.py", "tools/_utils.py")]
    return digest("".join(hashlib.sha256(path.read_bytes()).hexdigest() for path in files))


def _input_binding(context, receipt):
    if receipt['tool_name'] != 'compare_periods':
        return None
    name = receipt['arguments']['name']
    return context.workspace._publication_comparison_input_binding(
        name, receipt['data_identities'][name])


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
        'source_unit_binding': source_unit_binding(loop.context.analysis_state, receipt),
        'input_binding': _input_binding(loop.context, receipt)}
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
    from .native import resolve_native_products
    from data_agent.agent.context import AgentContext, get_current_context, use_agent_context
    current = get_current_context()
    if current is None or current.session_id != state.session_id:
        # These live session/process states cannot be reconstructed from an
        # owned dataset namespace. Preserve unknown rather than fabricate empty.
        if (receipt.get("tool_name") in {"list_skills", "list_mcp_servers"}
                or any(receipt.get(key) is not None for key in ("skills_binding", "mcp_binding"))):
            raise ContractError("product_currentness_unknown", "缺少同会话实际扩展运行所有者，历史目录不授当前产品资格。")
        # A cold Workbench read has no live turn. Rehydrate only this receipt's
        # owned persisted inputs into an isolated existing context, then use the
        # same verifier. No tools, task changes, saves or additional grants.
        context = AgentContext(session_id=state.session_id, project_name=state.project_name,
                               analysis_state=deepcopy(state), mcp_visible=False)
        with use_agent_context(context):
            if receipt.get('tool_name') == 'list_data':
                # This is the existing cold-reader owner, reconstructed from
                # actual owned snapshots and the same producer-owned asset.
                # Captured scope is replayed only by the original verifier;
                # it is never installed as a raw-read permission or new turn.
                from data_agent.agent.publication.contracts import validate_catalog_binding
                validate_catalog_binding(receipt.get('catalog_binding'), state.session_id)
                from data_agent.session.workspace_metadata import decode_workspace_metadata
                sessions = get_config().sessions_resolved.resolve()
                own = (sessions / state.session_id).resolve()
                path = (own / 'workspace_meta.json').resolve()
                if own == sessions or not own.is_relative_to(sessions) or not path.is_relative_to(own):
                    raise ContractError('product_original', '目录元数据不属于原会话。')
                raw = path.read_bytes()
                datasets, namespace = decode_workspace_metadata(json.loads(raw))
                if namespace is None or not namespace['lineage_known']:
                    raise ContractError('product_currentness_unknown', '旧格式或部分目录没有已持久化的完整血缘，不能假作空目录。')
                for name in sorted(datasets):
                    if not context.workspace._restore_persisted_snapshot(name):
                        raise ContractError('product_source_stale', '目录来源的实际持久快照或身份不可核。')
                if not context.workspace._restore_persisted_namespace_metadata():
                    raise ContractError('product_source_stale', '完整目录身份、帧或血缘快照不一致。')
                result = resolve_native_products(session_id=state.session_id, receipt_id=receipt['id'], result_paths=())
                if (path.read_bytes() != raw or any(not persisted_receipt_identity_matches(
                        state.session_id, name, info['data_identity']) for name, info in datasets.items())):
                    raise ContractError('product_source_stale', '目录持久来源在读取期间变化。')
                return result
            for name, identity in receipt.get('data_identities', {}).items():
                if (not context.workspace._restore_persisted_snapshot(name)
                        or not context.workspace._receipt_identity_matches(name, identity)):
                    raise ContractError('product_source_stale', '原计算来源版本或原件不可核，不能冷读为当前产品。')
            return read_products(context.analysis_state, receipt)
    if not ref:
        return resolve_native_products(session_id=state.session_id,receipt_id=receipt['id'],result_paths=())
    # Reuse arithmetic, never the original plan, path, permission or source
    # decision. Reopen those exact originals on every current use.
    from .facts import load_receipt_result
    _, actual_receipt, _, _ = load_receipt_result(session_id=state.session_id, receipt_id=receipt['id'])
    if actual_receipt != receipt:
        raise ContractError('product_receipt_identity', 'Current receipt owner changed.')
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
            or sealed.get("receipt") != original):
        raise ContractError("product_contract", "原回执、归属或核验合同变化。")
    if sealed.get('implementation') != _implementation():
        # An old seal no longer reuses verification. Rebuild from its original
        # receipt with today's verifier and source/permission fences; never run
        # a tool or trust the sealed payload's historical admission decision.
        return resolve_native_products(session_id=state.session_id,receipt_id=receipt['id'],result_paths=())
    from .facts import artifact_identity_matches
    if not artifact_identity_matches(state.session_id, {"session_id": state.session_id, **receipt["detail_ref"]}):
        raise ContractError("product_result_original", "原计算结果字节不可核。")
    if not receipt.get("data_identities") or any(not persisted_receipt_identity_matches(state.session_id, n, identity)
                                                for n, identity in receipt["data_identities"].items()):
        raise ContractError("product_source_stale", "原计算来源版本或权限已变化。")
    if sealed.get('input_binding') != _input_binding(current, receipt):
        raise ContractError('product_input_binding', 'Original comparison metadata changed.')
    from .source_units import source_unit_binding
    if sealed['source_unit_binding'] != source_unit_binding(state, receipt):
        raise ContractError('product_unit_binding', '原单位声明或其业务归属已变化，不能复用旧产品。')
    return deepcopy(sealed["claims"]), deepcopy(sealed["gaps"])


def current_results(state, *, current_request=None):
    if state is None:
        return []
    from .deliveries import catalogue
    from .presentation_scope import presentation_products
    from .renderer import artifact_text
    groups = []
    business = None
    if current_request:
        from .requirements import load_confirmed_scope_requirements
        from data_agent.session.history import load_canonical_history
        effective = load_confirmed_scope_requirements(state, load_canonical_history(state.session_id))
        current_request = next((r for r in effective if r['id'] == current_request['id']), None)
        if current_request:
            business = next((r for r in effective if r['id'] == current_request.get('business_requirement_id')), current_request)
    from .runtime import read_answer
    accepted_claims = set()
    completed_receipts = set()
    receipt_owners = {r['id']:r.get('request_requirement_id') for r in state.tool_receipts}
    for reference in state.accepted_answers:
        try:
            answer = read_answer(state.session_id, reference)
            accepted_claims.update(t["ref"] for t in answer["render_trace"]
                                   if t.get("kind") == "claim" and t.get("disposition") == "accepted")
            answered = {o['requirement_id'] for o in answer['requirement_outcomes'] if o['status']=='answered'}
            completed_roots = {req['id'] for req in answer['source_snapshot']['requirements']
                               if req.get('request_root') and req['id'] in answered}
            # Optional preview/method metadata from a completed request is
            # still readable in its receipts. It is no longer a current
            # calculation merely because it was not selected for the AA.
            completed_receipts.update(proof['receipt_id']
                for claim in answer['source_snapshot']['claims'] for proof in claim['basis_refs']
                if receipt_owners.get(proof['receipt_id']) in completed_roots)
        except (ValueError, OSError, KeyError, TypeError):
            pass
    active = {r['id'] for r in state.answer_requirements if r.get('lifecycle_status') == 'active'}
    from .requirements import business_receipt_current
    chart_receipts = {}
    for receipt in state.tool_receipts:
        if receipt['id'] in completed_receipts:
            continue
        if (current_request and receipt.get('tool_name') == 'create_chart'
                and receipt.get('request_requirement_id') == current_request['id']
                and active.intersection(receipt.get('requirement_ids', []))
                and business_receipt_current(state, receipt)):
            chart_receipts[receipt['id']] = receipt
        from .native import RESULT_FIELDS
        if (not receipt.get('product_ref') and receipt.get('tool_name') not in set(RESULT_FIELDS) | {'compare_periods','describe_dataset'}):
            continue
        if not active.intersection(receipt.get('requirement_ids', [])):
            continue
        if not business_receipt_current(state, receipt):
            continue
        try:
            claims, gaps = read_products(state, receipt)
            visible = [c for c in claims if c['id'] not in accepted_claims]
            if not visible and not gaps:
                continue
            direct = set(presentation_products(current_request, catalogue(visible, state=state),
                [receipt], business=business)[1]) if current_request and receipt.get('request_requirement_id') == current_request['id'] else set()
            if receipt.get('tool_name') in {'read_file', 'list_files'} and not direct:
                continue  # Supporting reads stay in receipts, not primary analysis output.
            from .renderer import verified_limit_text
            limits = [verified_limit_text(g['public_context']) for g in gaps if g.get('public_context')]
            def render_selected(selected):
                from .renderer import Renderer
                renderer = Renderer()
                renderer.bind_products(selected)
                for claim in selected:
                    renderer.add_claim(claim, context=claims, part_id=claim['id'], ref=claim['id'])
                return '\n\n'.join([renderer.body, *limits]).strip()
            result = {'id': receipt['id'], 'status': 'partial' if gaps else 'ready', 'receipt_id': receipt['id'],
                'label': ('已核计算与范围缺口；原请求完成另行裁决' if gaps
                                            else '已核计算产品；原请求完成另行裁决'),
                'rendered_content': render_selected(visible),
                'view_digest': digest(encode({'claims': visible, 'gaps': gaps}))}
            if current_request and receipt.get('request_requirement_id') == current_request['id']:
                if direct:
                    result['reply_content'] = render_selected([c for c in visible if c['id'] in direct])
            groups.append(result)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            groups.append({'id': receipt['id'], 'status': 'stale' if getattr(exc, 'code', '') == 'product_source_stale' else 'unavailable',
                'label': '当前计算产品不可用', 'rendered_content': '', 'code': getattr(exc, 'code', 'product_unavailable')})
    if chart_receipts:
        # Same receipt, metadata, artifact SHA and source fence as final save.
        from .runtime import collect_products
        try:
            _, artifacts, _, _, _ = collect_products(state, state.session_id, receipt_ids=set(chart_receipts))
        except (ValueError, OSError, KeyError, TypeError):
            artifacts = []
        direct = set(presentation_products(current_request, catalogue([], artifacts, state=state),
                                           chart_receipts.values(), business=business)[1])
        for artifact in artifacts:
            if artifact['id'] not in direct or artifact['type'] != 'chart' or artifact['target'].get('completion_gap'):
                continue
            rid = artifact['target']['receipt_id']
            body = artifact_text(artifact)
            chart = {**artifact, 'path': f"sessions/{state.session_id}/{artifact['path']}"}
            groups.append({'id': rid, 'status': 'ready', 'receipt_id': rid,
                           'label': '已核图表', 'rendered_content': body, 'reply_content': body,
                           'reply_artifacts': [{k: chart[k] for k in ('id', 'path', 'type', 'description', 'sha256')}],
                           'view_digest': digest(encode(artifact))})
    return groups
