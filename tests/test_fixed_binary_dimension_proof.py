"""C13 fixed-code math proof through real source, guard and original producer.

Proposed test bytes only until root integrates and freezes the exact candidate.
No success receipt, confirmation or method result is mocked.
"""
from data_agent.agent.confirmation import runtime as confirmation_runtime
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path

import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine
from tests.support.native_method_cases import _did_frame
from tests.support.publication_runtime import (
    kernel_request_frame, native_operation_request, native_tool_receipt,
)
from data_agent.agent.artifact_refs import (
    FixedBinaryDimensionUse, current_field_decisions, declared_field_question,
    normalize_declared_field_uses,
)
from data_agent.agent.publication.contracts import ContractError
from data_agent.agent.publication.turns import admit_native_call
from data_agent.llm.client import ToolCall
from data_agent.tools.registry import registry


CONTENT = ('分析上传数据，将其命名为experiment，按treat和period的0/1四组报告outcome的DID点估计'
           '及95%区间；平行趋势未验证。')
ARGS = {'name': 'experiment', 'treatment_col': 'treat', 'outcome_col': 'outcome', 'time_col': 'period'}


def _source(engine, frame=None):
    loop, cfg = engine
    frame = _did_frame() if frame is None else frame
    source = cfg.workspace_resolved / 'inbox' / 'binary-original.csv'
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(frame.to_csv(index=False).encode('utf-8'))
    native_operation_request(loop, '读取原binary-original.csv为experiment，保留原数据。', ['load_data'])
    from tests.support.execution_authorization import authorize_existing_request
    authorize_existing_request(loop,permitted='all',proposed=[ToolCall('authored-input','load_data',{'source':str(source),'name':'experiment'})],files=[{'path':str(source),'sha256':'sha256:'+hashlib.sha256(source.read_bytes()).hexdigest()}])
    receipt, loaded = native_tool_receipt(loop, 'registry', 'load_data',
                                         {'source': str(source), 'name': 'experiment'})
    assert receipt and loaded['status'] == 'loaded', loaded
    return loop, cfg


def _begin(loop, content=CONTENT):
    native_operation_request(loop, content, ['start_analysis', 'causal_analysis'])
    receipt, started = native_tool_receipt(loop, 'registry', 'start_analysis', {'datasets': ['experiment']})
    assert receipt and started['status'] == 'started', started


def _admit(loop, arguments=ARGS):
    frame = kernel_request_frame(loop, ['causal_analysis'])
    definition = registry.get('causal_analysis')
    admitted = admit_native_call(loop, frame, ToolCall('fixed_binary_declare', 'causal_analysis', dict(arguments)),
                                 definition, dict(arguments))
    assert admitted['method']==definition.name and admitted['method_parameters']==definition.effective_arguments(arguments),admitted
    raw = definition.input_fields(loop.context, dict(arguments))
    assert any(type(atom) is FixedBinaryDimensionUse
               for values in raw['experiment'].values() for atom in values)
    return definition, raw, current_field_decisions(loop.context.analysis_state, ['experiment'])


def _question(loop, definition, raw, *, arguments=ARGS, decisions=None):
    return declared_field_question(loop.context.analysis_state, normalize_declared_field_uses(raw),
        tool_name=definition.name, decisions=decisions, declared_uses=raw,
        context=loop.context, arguments=dict(arguments), guarded_scope=loop.context.workspace_scope,
        producer=definition.input_fields)


def _records(loop):
    return confirmation_runtime.confirmation_service(loop)._store(loop.session_id).load_records()


@pytest.mark.parametrize('route', ['direct', 'registry', 'automatic'])
def test_fixed_binary_did_uses_real_current_proof_without_resolving_a_risk(engine, route):
    loop, _ = _source(engine)
    originals = {Path(record['artifact_path']): Path(record['artifact_path']).read_bytes()
                 for record in loop.context.analysis_state.cleaning_logs}
    _begin(loop)
    receipt, result = native_tool_receipt(loop, route, 'causal_analysis', dict(ARGS))
    assert receipt and 'error' not in result, result
    assert result['did_effect'] == 4 and result['ci_95'] == [.08, 7.92]
    assert result['assumptions']['parallel_trends'] == 'unverified'
    assert result['assumptions']['independent_groups'] == 'unverified'
    assert result['cell_counts'] == {f'treatment={t}_period={p}': 2 for t in (0, 1) for p in (0, 1)}
    assert not _records(loop)
    assert all(path.read_bytes() == raw for path, raw in originals.items())


def test_nonbinary_values_keep_original_method_rejection_before_any_extra_card(engine):
    frame = _did_frame()
    frame.loc[0, 'treat'] = 2
    loop, _ = _source(engine, frame)
    _begin(loop)
    before = [r['id'] for r in loop.context.analysis_state.tool_receipts]
    with pytest.raises(ContractError) as refused:
        _admit(loop)
    assert refused.value.code == 'invalid_did_input'
    assert str(refused.value) == 'treatment_col 与 time_col 必须使用 0/1，不能截断或忽略其他组/期。'
    assert [r['id'] for r in loop.context.analysis_state.tool_receipts] == before
    assert not _records(loop)


@pytest.mark.parametrize('case', ['empty', 'all_missing_outcome', 'bool'])
def test_shared_method_input_owner_preserves_empty_missing_and_bool_boundaries(engine, case):
    frame = _did_frame()
    if case == 'empty':
        frame = frame.iloc[:0].copy()
    elif case == 'all_missing_outcome':
        frame['outcome'] = float('nan')
    else:
        frame[['treat', 'period']] = frame[['treat', 'period']].astype(bool)
    loop, _ = _source(engine, frame)
    _begin(loop)
    receipt, result = native_tool_receipt(loop, 'registry', 'causal_analysis', dict(ARGS))
    assert receipt and 'error' not in result, result
    if case == 'bool':
        assert result['did_effect'] == 4 and result['ci_95'] == [.08, 7.92]
    else:
        assert result['did_effect'] is None and result['ci_95'] is None
        assert all(count == 0 for count in result['cell_counts'].values())
        assert result['total_observations'] == 0
        assert result['excluded_missing_rows'] == (0 if case == 'empty' else 8)
    assert not _records(loop)


def test_actual_parameter_change_requires_fresh_bound_proof(engine):
    loop, _ = _source(engine)
    _begin(loop)
    definition, raw, decisions = _admit(loop)
    assert _question(loop, definition, raw, decisions=decisions) is None
    changed = dict(ARGS, method='did')  # Same native default, distinct actual argument bytes.
    assert _question(loop, definition, raw, arguments=changed, decisions=decisions) is not None
    fresh = definition.input_fields(loop.context, changed)
    assert _question(loop, definition, fresh, arguments=changed, decisions=decisions) is None
    assert not _records(loop)


def test_new_original_request_does_not_reuse_previous_proof_even_with_forged_scope_retarget(engine):
    loop, _ = _source(engine)
    _begin(loop)
    definition, old, _ = _admit(loop)
    _begin(loop, CONTENT + '这是新的同源数学对比请求。')
    definition, fresh, decisions = _admit(loop)
    assert _question(loop, definition, old, decisions=decisions) is not None
    scope = loop.context.workspace_scope
    stale = {dataset: {column: {replace(atom, scope=scope) if type(atom) is FixedBinaryDimensionUse else atom
                               for atom in atoms} for column, atoms in columns.items()}
             for dataset, columns in old.items()}
    with pytest.raises(ContractError) as refused:
        _question(loop, definition, stale, decisions=decisions)
    assert refused.value.code == 'producer_field_contract'
    assert _question(loop, definition, fresh, decisions=decisions) is None
    assert not _records(loop)


def test_changed_source_version_rejects_old_proof_before_reading_new_rows(engine, monkeypatch):
    from tests.support.publication_inputs import read_original_frame
    from tests.support.source_units import external_source_write
    from data_agent.session.workspace import _read_persisted_snapshot
    loop,cfg=_source(engine)
    _begin(loop)
    definition,raw,decisions=_admit(loop)
    frame=read_original_frame(loop,'experiment')
    previous=loop.context.workspace._publication_data_identity('experiment')
    root=cfg.sessions_resolved/loop.session_id
    paths=[root/'workspace_meta.json',*[p for p in (root/'data').iterdir() if p.is_file()]]
    originals={p:p.read_bytes() for p in paths}
    frame['outcome']+=1
    external_source_write(loop,'experiment',frame)
    assert _read_persisted_snapshot(loop.session_id,'experiment')[0]['data_identity']!=previous
    def forbidden_raw_read(*args,**kwargs):
        raise AssertionError('Old proof must not enter the raw dataset reader after its source changed.')
    with monkeypatch.context() as old:
        old.setattr(type(loop.context.workspace),'get',forbidden_raw_read)
        assert _question(loop,definition,raw,decisions=decisions) is not None
    for path,original in originals.items():path.write_bytes(original)
    assert _question(loop,definition,raw,decisions=decisions) is None
    assert not _records(loop)


def test_original_permission_revocation_rejects_old_proof_without_source_reads(engine, monkeypatch):
    loop, _ = _source(engine)
    _begin(loop)
    definition, raw, decisions = _admit(loop)
    from tests.support.workspace_scope import authorize_scope
    native_operation_request(loop,'仅咨询方法；此请求不读取任何数据。',['ask_user_question'])
    authorize_scope(loop,datasets=())
    assert loop.context.workspace_scope.allowed_datasets==frozenset()
    def forbidden_raw_read(*args, **kwargs):
        raise AssertionError('Revoked proof must not read source rows.')
    monkeypatch.setattr(type(loop.context.workspace), 'get', forbidden_raw_read)
    assert _question(loop, definition, raw, decisions=decisions) is not None
    assert not _records(loop)


def test_same_stat_risk_artifact_tampering_cannot_reuse_bound_proof(engine):
    loop, _ = _source(engine)
    _begin(loop)
    definition, raw, decisions = _admit(loop)
    record = next(r for r in loop.context.analysis_state.cleaning_logs if r['dataset'] == 'experiment')
    path = Path(record['artifact_path'])
    before = path.read_bytes()
    stat = path.stat()
    changed = before.replace(b'needs_confirmation', b'needs_confirmatioN', 1)
    assert changed != before and len(changed) == len(before)
    path.write_bytes(changed)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert path.stat().st_mtime_ns == stat.st_mtime_ns
    assert hashlib.sha256(changed).hexdigest() != record['source_binding']['artifact_sha256']
    assert _question(loop, definition, raw, decisions=decisions) is not None
    assert not _records(loop)


@pytest.mark.parametrize('extra', ['dimension', 'unknown'])
def test_unproved_same_column_use_is_not_swallowed_by_one_fixed_binary_use(engine, extra):
    loop, _ = _source(engine)
    _begin(loop)
    definition, raw, decisions = _admit(loop)
    raw['experiment']['treat'].add(extra)
    question = _question(loop, definition, raw, decisions=decisions)
    assert question and 'treat' in question['risk_fields']
    assert not _records(loop)


def test_other_typed_risks_still_use_the_actual_original_card(engine):
    from data_agent.tools.data_io import _record_trust_workflow
    from tests.support.publication_inputs import read_original_frame
    loop, _ = _source(engine)
    _begin(loop)
    _admit(loop)
    _record_trust_workflow(session_id=loop.session_id, state=loop.context.analysis_state,
        dataset='experiment', df=read_original_frame(loop,'experiment'), applied=[],
        needs_confirm=[{'column': 'treat', 'suggested_type': 'ambiguous_numeric',
                        'reason': 'Authored typed risk; prose is not a policy input.'}],
        quality={}, interpretation_data={}, detail_path='')
    receipt, result = native_tool_receipt(loop, 'registry', 'causal_analysis', dict(ARGS))
    assert not receipt and result['status'] == 'suspended', result
    records = _records(loop)
    assert len(records) == 1
    record = next(iter(records.values()))
    assert record.response is None and record.resolution_params['host_risk_fields'] == ['treat']
    assert not any(r['tool_name'] == 'causal_analysis' for r in loop.context.analysis_state.tool_receipts)


def test_wire_shaped_or_unissued_proof_cannot_authorize_a_dimension(engine):
    loop, _ = _source(engine)
    _begin(loop)
    definition, raw, decisions = _admit(loop)
    real = next(atom for atom in raw['experiment']['treat'] if type(atom) is FixedBinaryDimensionUse)
    forged = replace(real, _issuer=object())
    for value in ({'role': 'dimension', 'literal_values': [0, 1]}, {forged},
                  {replace(real, _seal='非ASCII')}, {replace(real, binding_json=[])},
                  {replace(real, column=['treat'])}):
        with pytest.raises(ContractError) as refused:
            normalize_declared_field_uses({'experiment': {'treat': value}})
        assert refused.value.code == 'producer_field_contract'
    assert _question(loop, definition, raw, decisions=decisions) is None
    assert not _records(loop)


def test_genuine_atom_cannot_be_relabelled_or_rebound_to_another_same_log_column(engine):
    loop, _ = _source(engine)
    _begin(loop)
    definition, raw, decisions = _admit(loop)
    real = next(atom for atom in raw['experiment']['treat'] if type(atom) is FixedBinaryDimensionUse)
    issued = json.loads(real.binding_json)
    assert issued['proved_column'] == real.column and real.column in issued['columns']
    changed = dict(issued, proved_column='outcome', columns=['outcome'])
    for forged in (replace(real, column='outcome'),
                   replace(real, column='outcome', binding_json=json.dumps(changed)),
                   replace(real, binding_json='[]')):
        with pytest.raises(ContractError) as refused:
            normalize_declared_field_uses({'experiment': {'outcome': {forged}}})
        assert refused.value.code == 'producer_field_contract'
        # Even a caller that supplies normalized fields separately cannot use
        # a forged raw atom to skip the original same-log category decision.
        question = declared_field_question(loop.context.analysis_state,
            {'experiment': {'outcome': {'dimension'}}}, tool_name=definition.name,
            decisions=decisions, declared_uses={'experiment': {'outcome': {forged}}},
            context=loop.context, arguments=dict(ARGS), guarded_scope=loop.context.workspace_scope,
            producer=definition.input_fields)
        assert question and question['risk_fields'] == ['outcome']
    # A bad copy cannot silently collapse into a genuine object in a set.
    assert len({real, replace(real, _issuer=object())}) == 2
    assert not _records(loop)


def test_same_source_file_different_registered_producer_cannot_borrow_a_proof(engine):
    import inspect
    loop, _ = _source(engine)
    _begin(loop)
    definition, raw, decisions = _admit(loop)
    foreign = registry.get('ab_test').input_fields
    assert foreign is not definition.input_fields
    assert inspect.getsourcefile(foreign) == inspect.getsourcefile(definition.input_fields)
    question = declared_field_question(loop.context.analysis_state, normalize_declared_field_uses(raw),
        tool_name=definition.name, decisions=decisions, declared_uses=raw,
        context=loop.context, arguments=dict(ARGS), guarded_scope=loop.context.workspace_scope,
        producer=foreign)
    assert question and set(question['risk_fields']) == {'treat', 'period'}
    assert _question(loop, definition, raw, decisions=decisions) is None
    assert not _records(loop)


def test_original_callable_code_replacement_requires_fresh_proof(engine, monkeypatch):
    from data_agent.tools import statistics
    loop, _ = _source(engine)
    _begin(loop)
    definition, raw, decisions = _admit(loop)
    owner = statistics._did_partition_input
    original_code = owner.__code__
    # Return/algorithm preserving code-object change; a file hash alone misses it.
    monkeypatch.setattr(owner, '__code__', original_code.replace(co_firstlineno=original_code.co_firstlineno + 1))
    assert _question(loop, definition, raw, decisions=decisions) is not None
    fresh = definition.input_fields(loop.context, dict(ARGS))
    assert _question(loop, definition, fresh, decisions=decisions) is None
    assert not _records(loop)
