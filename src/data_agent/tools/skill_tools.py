"""Static analysis-method directory backed by version-controlled materials."""
import json

from data_agent.tools.registry import registry
from data_agent.skills.catalogue import MATERIALS_ROOT, method_catalogue
from data_agent.agent.publication.contracts import digest, encode

def _skills_catalog_snapshot(context):
    rows, originals = method_catalogue()
    result = {"skills": rows}
    binding = {"schema_version": "skills_catalog_binding.v2",
               "session_id": context.session_id,
               "permission_scope": "static_method_materials",
               "directories": [{"path": str(MATERIALS_ROOT.resolve()), "exists": True}],
               "files": originals, "snapshot_sha256": digest(encode(result))}
    return result, binding

def _capture_skills_binding(context):
    return _skills_catalog_snapshot(context)[1]

def _verify_skills_binding(context, receipt, result):
    from data_agent.agent.publication.source_scope import validate_skills_binding
    binding = receipt.get("skills_binding")
    validate_skills_binding(binding, context.session_id)
    if receipt["tool_name"] != "list_skills" or receipt["arguments"] or receipt.get("data_identities") or receipt.get("dataset_refs"):
        raise ValueError("Method directory invocation or source scope changed")
    actual, current = _skills_catalog_snapshot(context)
    if current != binding or encode(result) != encode(actual):
        raise ValueError("Method materials or directory bytes changed")
    return binding

@registry.register(
    name="list_skills",
    declare=lambda context, arguments: [{"kind": "table", "scope": {"datasets": [], "parameters": {
        "catalog_scope": "current_visible", "catalog_output": "skills"}}}],
    description="列出受版本控制的静态分析方法材料、版本、精确读取路径及SHA。材料供参考，不授予来源读取、计算或事实权限；按需用read_file读取methods/路径。",
    output_contract={"version": "native_business_product.v1", "adapter": "data_agent.agent.publication.native.resolve_native_products", "kinds": ["table"]},
    parameters={"type": "object", "properties": {}},
)
def list_skills() -> str:
    return json.dumps({"skills": method_catalogue()[0]}, ensure_ascii=False, indent=2)
