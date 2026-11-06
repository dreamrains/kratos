"""Lossless request-local representation of the existing single review.

These references share identical objects, never permissions or decisions. The
response digest still binds the original host request, not this projection.
"""
from collections import Counter
from copy import deepcopy

from .contracts import digest, encode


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


def shared_schema(schema):
    counts = Counter()
    has_references = False

    def collect(node):
        nonlocal has_references
        if isinstance(node, dict):
            has_references |= any(key in node for key in ('$ref', '$id', '$anchor', 'definitions'))
            counts[encode(node)] += 1
        return _map_schema(node, collect)

    collect(schema)
    # Existing JSON Schema reference scopes belong to their producer. Do not
    # rebase or reinterpret them in a representation optimization.
    if has_references:
        return deepcopy(schema)
    definitions = {}

    def factor(node):
        if isinstance(node, dict):
            key = encode(node)
            if counts[key] > 1 and len(key.encode('utf-8')) >= 192:
                name = schema_names.get(key)
                if name is None:
                    name = 's_' + str(len(schema_names))
                    schema_names[key] = name
                    definitions[name] = _map_schema(node, factor)
                return {'$ref': '#/definitions/' + name}
        return _map_schema(node, factor)

    schema_names = {}
    result = _map_schema(schema, factor)
    if definitions:
        result['definitions'] = definitions
    return result


def compact_review_view(view):
    if any(key in view for key in ('wire_layout', 'shared_values', 'reference_catalogs')):
        raise ValueError('Review view already contains reserved wire fields.')
    result = deepcopy(view)
    parts = {part['part_id']: part for part in result['parts']}
    if len(parts) != len(result['parts']):
        raise ValueError('Repeated review part identity.')
    for i, node in enumerate(result.get('answer_context', {}).get('nodes', [])):
        part = parts.get(node.get('part_id'))
        if part is not None and node == part:
            result['answer_context']['nodes'][i] = {'part_ref': part['part_id']}
    catalogs = {}
    for part in result['parts']:
        if 'reference_catalog' not in part:
            continue
        catalog = part.pop('reference_catalog')
        key = 'c_' + digest(encode(catalog)).split(':', 1)[1]
        if key in catalogs and catalogs[key] != catalog:
            raise ValueError('Review catalog identity collision.')
        catalogs[key] = catalog
        part['reference_catalog_ref'] = key
    if catalogs:
        result['reference_catalogs'] = catalogs
    original_schema = result['response_contract']
    result['response_contract'] = shared_schema(original_schema)
    # Share repeated host metadata, never trim a claim, source or history body.
    # Explicit locations distinguish our references from an identical-looking
    # dictionary in user data. Pool values are original, unmodified JSON.
    wanted = {'semantic_source_catalog', 'claim_refs', 'context_claim_ids',
              'business_context', 'business_task', 'business_answer_baselines',
              'business_history', 'source_data_identities', 'data_identities'}
    locations = []
    def collect(value, path=()):
        if isinstance(value, dict):
            for key, child in value.items():
                claim_metadata = len(path) == 2 and path[0] == 'claims' and key in {'scope', 'target', 'limitations'}
                binding_scope = len(path) == 5 and path[0] == 'parts' and path[2] == 'host_bindings' and path[-1] == 'proof' and key == 'scope'
                if key in wanted or claim_metadata or binding_scope:
                    locations.append(((*path, key), child))
                if key != 'response_contract':
                    collect(child, (*path, key))
        elif isinstance(value, list):
            for index, child in enumerate(value):
                collect(child, (*path, index))
    collect(result)
    counts = Counter(encode(value) for _, value in locations)
    selected = {key for key, count in counts.items() if count > 1 and len(key.encode('utf-8')) >= 128}
    shared, replaced, value_slots = {}, [], {}
    for path, value in sorted(locations, key=lambda item: len(item[0])):
        if any(tuple(path[:len(parent)]) == tuple(parent) for parent in replaced):
            continue
        canonical = encode(value)
        if canonical not in selected:
            continue
        key = value_slots.get(canonical)
        if key is None:
            key = 'v_' + str(len(value_slots))
            value_slots[canonical] = key
        owner = result
        for step in path[:-1]:
            owner = owner[step]
        shared[key] = deepcopy(value)
        owner[path[-1]] = {'$shared': key}
        replaced.append(list(path))
    if shared:
        result['shared_values'] = shared
    result['wire_layout'] = {'schema': WIRE_LAYOUT,
        'factored_schema': 'definitions' not in original_schema and 'definitions' in result['response_contract'],
        'shared_locations': replaced}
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
