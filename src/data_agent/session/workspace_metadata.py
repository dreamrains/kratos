"""Pure codec for the one existing workspace_meta asset; no I/O or authority."""
from copy import deepcopy
import hashlib
import json
SCHEMA='workspace_snapshot.v1'
def _json(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(',',':'))
def _alias(value):
    if (not isinstance(value,str) or not value or len(value)>128 or value in {'.','..'}
            or any(c in value for c in '/\\') or any(ord(c)<32 for c in value)):
        raise ValueError('workspace_metadata_alias')
def _datasets(value):
    if not isinstance(value,dict):raise ValueError('workspace_metadata_datasets')
    for name,info in value.items():
        _alias(name)
        if not isinstance(info,dict):raise ValueError('workspace_metadata_dataset')
        if 'data_identity' in info and not isinstance(info['data_identity'],dict):raise ValueError('workspace_metadata_identity')
    return value
def _state(datasets,value):
    if value is None:return None
    if (not isinstance(value,dict) or set(value)!={'lineage_known','lineage','transform_log','data_identities'}
            or type(value['lineage_known']) is not bool or not isinstance(value['lineage'],dict)
            or not isinstance(value['transform_log'],list) or not isinstance(value['data_identities'],dict)):
        raise ValueError('workspace_metadata_state')
    identities={name:info.get('data_identity',{}) for name,info in datasets.items()}
    for name,identity in value['data_identities'].items():
        _alias(name)
        if not isinstance(identity,dict):raise ValueError('workspace_metadata_identity')
    if value['lineage_known'] and _json(value['data_identities'])!=_json(identities):raise ValueError('workspace_metadata_versions')
    for target,lineage in value['lineage'].items():
        _alias(target)
        if not isinstance(lineage,dict) or not isinstance(lineage.get('expression'),str):raise ValueError('workspace_metadata_lineage')
        if set(lineage)=={'source','expression'}:sources=[lineage['source']]
        elif set(lineage)=={'sources','expression'} and isinstance(lineage['sources'],list):sources=lineage['sources']
        else:raise ValueError('workspace_metadata_lineage_shape')
        if not sources:raise ValueError('workspace_metadata_lineage_parent')
        for source in sources:_alias(source)
        # These are recorded historical aliases, not grants of current parent
        # access. Reload/relabel may legally move their old versions elsewhere;
        # do not reinterpret them against the new active alias or invent edges.
    for entry in value['transform_log']:
        if (not isinstance(entry,dict) or not {'from','op','to','timestamp'}<=set(entry)
                or not isinstance(entry['op'],str) or not entry['op']
                or not isinstance(entry['timestamp'],str) or not entry['timestamp']):raise ValueError('workspace_metadata_transform')
        _alias(entry['from']);_alias(entry['to'])
    _json(value)
    return value
def encode_workspace_metadata(datasets,lineage,transform_log,*,lineage_known,data_identities=None):
    datasets=deepcopy(_datasets(datasets))
    if lineage is None and transform_log is None and data_identities is None:
        if lineage_known:raise ValueError('workspace_metadata_unknown')
        state=None  # No old graph is known; do not invent an empty history.
    else:
        # An unavailable old snapshot keeps its actual original identities;
        # never relabel its graph as belonging to newly saved versions.
        state=_state(datasets,{'lineage_known':lineage_known,'lineage':deepcopy(lineage),'transform_log':deepcopy(transform_log),
            'data_identities':deepcopy(data_identities) if data_identities is not None else
                {name:deepcopy(info.get('data_identity',{})) for name,info in datasets.items()}})
    body={'schema':SCHEMA,'datasets':datasets,'workspace_state':state}
    return {**body,'snapshot_sha256':'sha256:'+hashlib.sha256(_json(body).encode('utf8')).hexdigest()}
def decode_workspace_metadata(value):
    if not isinstance(value,dict):raise ValueError('workspace_metadata_object')
    # Valid old aliases schema/datasets/etc map to info dicts, never a scalar marker.
    if not isinstance(value.get('schema'),str):return deepcopy(_datasets(value)),None
    if value['schema']!=SCHEMA or set(value)!={'schema','datasets','workspace_state','snapshot_sha256'}:raise ValueError('workspace_metadata_schema')
    body={key:value[key] for key in ('schema','datasets','workspace_state')}
    if value['snapshot_sha256']!='sha256:'+hashlib.sha256(_json(body).encode('utf8')).hexdigest():raise ValueError('workspace_metadata_digest')
    datasets=_datasets(value['datasets']);state=_state(datasets,value['workspace_state'])
    return deepcopy(datasets),deepcopy(state)
def workspace_metadata_datasets(value):
    """Same flat getter for old and new assets; envelope fields are not datasets."""
    return decode_workspace_metadata(value)[0]
