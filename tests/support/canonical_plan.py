"""Explicit migration of legitimate test callers; immutable originals stay raw."""
from copy import deepcopy


def canonical_business_specs(payload):
    payload = deepcopy(payload)
    for change in payload.get('plan_json', payload).get('turn_proposal', {}).get('changes', []):
        for delivery in change.get('deliveries', []):
            old = delivery['business_spec']
            if 'dataset_ref' not in old: continue
            assert old['window'] == {'kind': 'all_observations'}
            delivery['business_spec'] = {'datasets': [old['dataset_ref']], 'quantity': old['statistic'],
                **({'metrics': [old['metric']]} if old['metric'] is not None else {}),
                **({'parameters': old['parameters']} if 'parameters' in old else {})}
    return payload
