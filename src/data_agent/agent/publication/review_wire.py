"""Historical read-only expansion of compacted review wire views.

The compaction writer retired with the v6 protocol cut (plan §3.4.4 裁决
协议目标形态第 4 条): current views ship plain. This reader remains only so
sealed v1/v2 wire originals stay exactly inspectable; it never admits a
model decision.
"""
from copy import deepcopy


WIRE_LAYOUT = 'publication_review_wire.v2'


def _map_schema(node, visit):
    """Traverse Draft7 schema positions; enum/const values are ordinary data."""
    if not isinstance(node, dict):
        return deepcopy(node)
    result = deepcopy(node)
    for key in ('properties', 'patternProperties', 'definitions'):
        if key in result:
            result[key] = {name: visit(value) for name, value in result[key].items()}
    for key in ('additionalProperties', 'additionalItems', 'contains', 'propertyNames',
                'if', 'then', 'else', 'not'):
        if key in result:
            result[key] = visit(result[key])
    if 'items' in result:
        value = result['items']
        result['items'] = [visit(item) for item in value] if isinstance(value, list) else visit(value)
    for key in ('allOf', 'anyOf', 'oneOf'):
        if key in result:
            result[key] = [visit(item) for item in result[key]]
    if 'dependencies' in result:
        result['dependencies'] = {key: visit(value) if isinstance(value, (dict, bool)) else deepcopy(value)
                                  for key, value in result['dependencies'].items()}
    return result


def expand_review_view(view):
    """Exact inspection/fixture reader; never used to admit a model decision."""
    layout = view.get('wire_layout', {})
    if not isinstance(layout, dict) or layout.get('schema') not in {WIRE_LAYOUT, 'publication_review_wire.v1'}:
        return deepcopy(view)
    result = deepcopy(view)
    result.pop('wire_layout')
    shared = result.pop('shared_values', {})
    for path in layout.get('shared_locations', []):
        if not isinstance(path, list) or not path:
            raise ValueError('Invalid shared review location.')
        owner = result
        for step in path[:-1]:
            owner = owner[step]
        ref = owner[path[-1]]
        if not isinstance(ref, dict) or set(ref) != {'$shared'} or ref['$shared'] not in shared:
            raise ValueError('Shared review reference has no exact original value.')
        owner[path[-1]] = deepcopy(shared[ref['$shared']])
    catalogs = result.pop('reference_catalogs', {})
    for part in result['parts']:
        if 'reference_catalog_ref' in part:
            part['reference_catalog'] = deepcopy(catalogs[part.pop('reference_catalog_ref')])
    parts = {part['part_id']: part for part in result['parts']}
    if len(parts) != len(result['parts']):
        raise ValueError('Repeated review part identity.')
    if 'answer_context' in result:
        result['answer_context']['nodes'] = [deepcopy(parts[node['part_ref']])
            if set(node) == {'part_ref'} else node for node in result['answer_context'].get('nodes', [])]
    schema = result['response_contract']
    definitions = schema.get('definitions', {})
    if layout['factored_schema']:
        def expand(node, stack=()):
            if isinstance(node, dict) and set(node) == {'$ref'}:
                ref = node['$ref']
                if not ref.startswith('#/definitions/s_') or ref in stack:
                    raise ValueError('Foreign or recursive schema reference.')
                return expand(definitions[ref.removeprefix('#/definitions/')], (*stack, ref))
            return _map_schema(node, lambda child: expand(child, stack))
        result['response_contract'] = expand({k: v for k, v in schema.items() if k != 'definitions'})
    return result
