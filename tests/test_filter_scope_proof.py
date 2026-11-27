"""Bounded filter provenance: cheap producer math and actual native consumers.

Frozen means20/30 and row identities are independent test data. No matcher
creates their expected values; no patched guard supplies an expected refusal.
"""
from tests.support.component_drafts import model_product_slots
from tests.support.execution_authorization import FixedAuthorizationClient
from hashlib import sha256
from data_agent.tools.registry import registry
from data_agent.agent.confirmation import runtime as confirmation_runtime
import data_agent.agent.publication.source_archives as _owner_data_agent_agent_publication_source_archives
import data_agent.agent.publication.facts as _owner_data_agent_agent_publication_facts
import data_agent.agent.publication.answer_source as _owner_data_agent_agent_publication_answer_source
import data_agent.agent.publication.snapshots as _owner_data_agent_agent_publication_snapshots
import data_agent.agent.publication.products as _owner_data_agent_agent_publication_products
from data_agent.agent.publication import runtime as _publication_owner
from tests.support.rewrite_author import rewrite_response
from data_agent.agent.publication import accepted_answers as accepted_answer_owner
from tests.support.publication_runtime import is_publication_review, decode_review_request
from contextvars import Context
from copy import deepcopy
import json

import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine


CONDITION = "day >= '2026-09-07' and day <= '2026-09-12'"
WINDOW = {'start_date': '2026-09-07', 'end_date': '2026-09-12', 'filters': {'date_column': 'day'}}


def _frame():
    return pd.DataFrame({'day': pd.date_range('2026-09-01', periods=12),
                         'amount': [10] * 6 + [30] * 6, 'row_id': list(range(12))})


def _scope(dataset, parameters=None):
    return {'datasets': [dataset], 'metrics': ['amount'], 'quantity': 'mean',
            **({'parameters': parameters} if parameters is not None else {})}


def _delivery(scope):
    return {'id': 'independent_requested_mean', 'kind': 'measurement', 'scope': scope}


@pytest.mark.parametrize('condition,expected', [
    (CONDITION, WINDOW),
    ("(day <= '2026-09-12') and (day >= '2026-09-07')", WINDOW),
    ("day > '2026-09-07' and day <= '2026-09-12'", None),
    ("day >= '2026-09-07' or day <= '2026-09-12'", None),
    ("not(day < '2026-09-07') and day <= '2026-09-12'", None),
    ("day >= '2026-09-07' and other <= '2026-09-12'", None),
    ("day >= '2026-09-07' and day <= '2026-09-12' and amount >= 0", None),
    ("day >= lower and day <= upper", None),
    ("day >= date('2026-09-07') and day <= '2026-09-12'", None),
    ("day >= '2026-09-12' and day <= '2026-09-07'", None),
    ("day >= '2026-9-07' and day <= '2026-09-12'", None),
    ("day >= '2026-02-30' and day <= '2026-09-12'", None),
])
def test_literal_grammar_is_actual_condition_only(condition, expected):
    from data_agent.tools.data_transform import literal_date_filter_scope
    parsed = literal_date_filter_scope({'name': 'original', 'operation': 'filter', 'condition': condition})
    assert (None if parsed is None else parsed['parameters']) == expected


def test_literal_grammar_uses_original_structured_parameter_precedence():
    from data_agent.tools.data_transform import literal_date_filter_scope
    args = {'name': 'original', 'operation': 'filter', 'condition': CONDITION,
            'params': json.dumps({'condition': "day >= '2026-09-08' and day <= '2026-09-11'"})}
    assert literal_date_filter_scope(args)['parameters'] == WINDOW
    args['condition'] = 'amount > 0'
    assert literal_date_filter_scope(args) is None


def _storage_filter(engine, frame, condition=CONDITION):
    """Actual producer/storage originals, without granting a forged window proof."""
    from tests.support.publication_inputs import persist_original_data
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    loop,cfg=engine
    persist_original_data(loop,'original',frame)
    native_operation_request(loop,'对 original 实际执行过滤并核结果；条件：'+condition,
        ['transform_data','describe_dataset'])
    arguments={'name':'original','operation':'filter','condition':condition,'save_as':'actual_child'}
    receipt,result=native_tool_receipt(loop,'registry','transform_data',arguments)
    assert receipt and result.get('dataset')=='actual_child',result
    ws=loop.context.workspace
    source=ws._publication_data_identity('original')
    child=ws._publication_data_identity('actual_child')
    return ws,arguments,source,child


@pytest.mark.parametrize('fault', [None, 'duplicate_row', 'substituted_value', 'index', 'column_order', 'dtype'])
def test_storage_replays_complete_native_frame_instead_of_count_minmax_or_mean(engine, monkeypatch, fault):
    from data_agent.session.workspace import Workspace, _read_persisted_snapshot
    original_derive = Workspace.derive
    fired = []

    def producer_write(storage, source, name, frame, expression='', *, column_algebra=None):
        actual = frame.copy(deep=True)
        if fault and name == 'actual_child':
            fired.append(fault)
            if fault == 'duplicate_row':
                actual.iloc[2] = actual.iloc[1]
            elif fault == 'substituted_value':
                actual.loc[actual.index[1], 'row_id'] = 999
            elif fault == 'index':
                actual.index = pd.RangeIndex(len(actual))
            elif fault == 'column_order':
                actual = actual[['amount', 'day', 'row_id']]
            else:
                actual['amount'] = actual['amount'].astype('float64')
        return original_derive(storage, source, name, actual, expression, column_algebra=column_algebra)

    monkeypatch.setattr(Workspace, 'derive', producer_write)
    ws, args, source, child = _storage_filter(engine, _frame())
    loop, cfg = engine
    actual = _read_persisted_snapshot(loop.session_id, 'actual_child', sessions_root=cfg.sessions_resolved)[1]
    assert len(actual) == 6 and actual['amount'].mean() == 30
    assert actual['day'].min() == pd.Timestamp('2026-09-07')
    assert actual['day'].max() == pd.Timestamp('2026-09-12')
    proof = ws._publication_filter_scope('original', 'actual_child', args, source, child)
    assert bool(proof) is (fault is None)
    assert fired == ([] if fault is None else [fault])
    if proof:
        assert proof['parameters'] == WINDOW and proof['source_data_identity'] == source
        assert proof['child_data_identity'] == child


@pytest.mark.parametrize('dates', ['intraday', 'timezone', 'missing', 'strings'])
def test_other_date_semantics_keep_real_query_without_certifying_a_calendar_window(engine, dates):
    frame = _frame()
    condition = CONDITION
    if dates == 'intraday':
        frame['day'] = frame['day'] + pd.Timedelta(hours=12)
    elif dates == 'timezone':
        frame['day'] = frame['day'].dt.tz_localize('UTC')
        # Retain the actual method's aware comparison semantics. These
        # timezone literals deliberately lie outside date-only certification.
        condition = "day >= '2026-09-07T00:00:00+00:00' and day <= '2026-09-12T00:00:00+00:00'"
    elif dates == 'missing':
        frame.loc[0, 'day'] = pd.NaT
    else:
        frame['day'] = frame['day'].dt.strftime('%Y-%m-%d')
    ws, args, source, child = _storage_filter(engine, frame, condition)
    assert ws._publication_filter_scope('original', 'actual_child', args, source, child) is None


@pytest.mark.parametrize('empty', [False, True], ids=['observed_zero', 'empty_unknown'])
def test_real_filter_and_describe_preserve_zero_versus_empty_unknown(engine, empty):
    frame = _frame()
    frame['amount'] = 0
    condition = "day >= '2027-09-07' and day <= '2027-09-12'" if empty else CONDITION
    ws, args, source, child = _storage_filter(engine, frame, condition)
    assert ws._publication_filter_scope('original', 'actual_child', args, source, child) is not None
    from tests.support.publication_runtime import native_tool_receipt
    receipt,detail=native_tool_receipt(engine[0],'registry','describe_dataset',{'name':'actual_child','record_count':True,'sum_columns':['amount']})
    assert receipt,detail
    amount, = [field for field in detail['field_statistics'] if field['name'] == 'amount']
    assert detail['shape']['rows'] == (0 if empty else 6)
    assert amount['stats']['mean'] == (None if empty else 0)
    assert amount['stats']['sum'] == (None if empty else 0)


def _run_filter_actions(loop, prompt, actions, *, authorization_author):
    """Dispatch the declared dependent actions in one real response frame."""
    from data_agent.agent.publication.facts import load_receipt_result
    from data_agent.llm.client import Response, ToolCall, bind_request_frame
    from data_agent.session.uploads import current_request_uploads
    from tests.support.publication_runtime import native_operation_request, kernel_request_frame
    from uuid import uuid4

    names = [name for name, _ in actions]
    root = native_operation_request(loop, prompt, names)
    if uploads := current_request_uploads(loop, root['source_message_ref']):
        loop._publication_request_view['current_uploads'] = uploads
    frame = kernel_request_frame(loop, names)
    calls = []
    for name, arguments in actions:
        arguments = deepcopy(arguments)
        for proposal in arguments.get('obligations', ()):
            if proposal.get('source_ref') == '$original_message':
                proposal['source_ref'] = json.loads(frame.view_json)['request_source']['message_ref']
        calls.append(ToolCall('filter_' + uuid4().hex, name, arguments))
    with bind_request_frame(frame):
        response = Response(tool_calls=calls)
    loop.messages.append({'role': 'assistant', 'content': '', 'tool_calls': [
        {'id': call.id, 'type': 'function',
         'function': {'name': call.name, 'arguments': json.dumps(call.arguments, ensure_ascii=False)}} for call in calls]})
    auxiliary = loop.auxiliary_llm_client
    try:
        loop.auxiliary_llm_client = authorization_author
        events = list(loop._process_tool_calls(response, 0))
    finally:
        loop.auxiliary_llm_client = auxiliary
    results = []
    from data_agent.agent.operation_contracts import operation_requested
    for call in calls:
        matches = [r for r in loop.context.analysis_state.tool_receipts if r['tool_call_id'] == call.id]
        if not matches:
            tool_result = next((m for m in loop.messages if m.get('tool_call_id') == call.id), None)
            pytest.fail(str((call.name, tool_result or events[-2:])))
        receipt, = matches
        _, _, result, _ = load_receipt_result(session_id=loop.session_id, receipt_id=receipt['id'],
            operation=operation_requested(call.name,call.arguments))
        results.append((receipt['id'], result))
    return root, results


def _native_describe(engine, *, condition=CONDITION, operation='filter'):
    from data_agent.agent.publication.native import resolve_native_products
    loop, cfg = engine
    file = cfg.workspace_resolved / 'inbox' / 'literal-original.csv'
    file.parent.mkdir(parents=True, exist_ok=True)
    # The actual input is independent fixed data; no production calculation
    # manufactures expected20/30 or the selected original row identities.
    file.write_text(_frame().to_csv(index=False), encoding='utf-8')
    actions = [('load_data', {'source': str(file), 'name': 'original'}),
               ('start_analysis', {'datasets': ['original']})]
    child = 'original'
    if operation != 'unfiltered':
        arguments = {'name': 'original', 'operation': operation, 'save_as': 'native_child'}
        arguments.update({'condition': condition} if operation == 'filter' else {'rename_mapping': {'row_id': 'row_key'}})
        actions.append(('transform_data', arguments))
        child = 'native_child'
    actions.append(('describe_dataset', {'name': child, 'record_count': True, 'sum_columns': ['amount']}))
    author=FixedAuthorizationClient(permitted=('load_data','start_analysis','transform_data','describe_dataset'),
        files=[{'path':str(file.resolve()),'sha256':'sha256:'+sha256(file.read_bytes()).hexdigest()}])
    _, results = _run_filter_actions(loop, '读取真实原表；执行明确筛选或重命名并计算原amount均值。', actions,
        authorization_author=author)
    assert results[0][1]['status'] == 'loaded' and results[1][1]['status'] == 'started'
    if operation != 'unfiltered':
        assert results[2][1]['dataset'] == child
    rid, _ = results[-1]
    claims, _ = resolve_native_products(session_id=loop.session_id, receipt_id=rid)
    for claim in claims:
        if claim.get('derivation', {}).get('operator') == 'inclusive_calendar_days':
            assert 'source_scope' not in claim['target']  # Separate original operand proof.
            assert claim['target']['dataset'] == child
    mean, = [c for c in claims if c['target'].get('statistic') == 'mean' and c['target'].get('metric') == 'amount']
    return loop, cfg, file, mean


def test_actual_filter_describe_has_one_symmetric_child_and_parent_window_fact(engine):
    from data_agent.agent.publication.deliveries import catalogue, matches, subject_row
    from data_agent.agent.publication.source_scope import project_filter_claim_subject, validate_filter_source_scope
    from data_agent.agent.publication.source_archives import revalidate_filter_source_scope
    loop, _, _, mean = _native_describe(engine)
    proof = validate_filter_source_scope(mean)
    assert mean['value'] == 30 and proof['parameters'] == WINDOW
    assert mean['target']['dataset'] == mean['scope']['dataset'] == 'native_child'
    assert mean['target']['business_product']['parameters'] == {}
    row, = catalogue([mean], state=loop.context.analysis_state)
    parent = {'original': proof['source_data_identity']}
    child = {'native_child': proof['child_data_identity']}
    assert matches(_delivery(_scope('native_child')), row, child, explicit=True)
    assert matches(_delivery(_scope('original', WINDOW)), row, parent, explicit=True)
    assert not matches(_delivery(_scope('original')), row, parent, explicit=True)
    wrong = {**WINDOW, 'filters': {'date_column': 'other'}}
    assert not matches(_delivery(_scope('original', wrong)), row, parent, explicit=True)
    selected = project_filter_claim_subject(mean, _scope('original', WINDOW), parent)
    assert selected['id'] == mean['id'] and selected['value'] == mean['value']
    assert selected['basis_refs'] == mean['basis_refs'] and selected['target']['parameters'] == registry.get(selected['target']['tool']).effective_arguments(mean['target']['parameters'])
    assert selected['target']['dataset'] == selected['scope']['dataset'] == 'original'
    assert selected['target']['business_product']['parameters'] == WINDOW
    assert project_filter_claim_subject(selected, _scope('original', WINDOW), parent) == selected
    selected_row, = catalogue([selected], state=loop.context.analysis_state)
    assert matches(_delivery(_scope('native_child')), selected_row, child, explicit=True)
    assert matches(_delivery(_scope('original', WINDOW)), selected_row, parent, explicit=True)
    assert subject_row(_delivery(_scope('native_child')), selected_row, child)['parameters'] == {}
    assert not matches(_delivery(_scope('original')), selected_row, parent, explicit=True)
    restored = project_filter_claim_subject(selected, _scope('native_child'), child)
    assert restored['id'] == selected['id'] and restored['value'] == 30
    assert restored['target']['dataset'] == restored['scope']['dataset'] == 'native_child'
    assert restored['target']['business_product']['parameters'] == {}
    assert restored['target']['parameters'] == registry.get(restored['target']['tool']).effective_arguments(mean['target']['parameters'])
    assert revalidate_filter_source_scope(restored) is None
    assert revalidate_filter_source_scope(selected) == proof
    missing = deepcopy(mean)
    missing['target'].pop('source_scope')
    missing['basis_refs'] = missing['basis_refs'][:1]
    missing_row, = catalogue([missing], state=loop.context.analysis_state)
    assert matches(_delivery(_scope('native_child')), missing_row, child, explicit=True)
    assert not matches(_delivery(_scope('original', WINDOW)), missing_row, parent, explicit=True)
    assert not matches(_delivery(_scope('original')), missing_row, parent, explicit=True)


@pytest.mark.parametrize('operation,condition,expected', [
    ('unfiltered', CONDITION, 20),
    ('rename', CONDITION, 20),
    ('filter', CONDITION + ' and amount > 0', 30),
])
def test_original_describe_and_nonfilter_or_unsupported_filter_keep_actual_child_products(engine, operation, condition, expected):
    from data_agent.agent.publication.deliveries import catalogue, matches
    loop, _, _, mean = _native_describe(engine, condition=condition, operation=operation)
    assert mean['value'] == expected and 'source_scope' not in mean['target']
    if operation == 'filter':
        child = mean['target']['subject_data_identities']
        row, = catalogue([mean], state=loop.context.analysis_state)
        assert matches(_delivery(_scope('native_child')), row, child, explicit=True)
        parent = {'original': loop.context.workspace._publication_data_identity('original')}
        assert not matches(_delivery(_scope('original', WINDOW)), row, parent, explicit=True)
        assert not matches(_delivery(_scope('original')), row, parent, explicit=True)


@pytest.mark.parametrize('fault', ['source_bytes', 'producer_bytes', 'foreign_session'])
def test_actual_filter_proof_fresh_fence_rejects_original_changes(engine, fault):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.publication.source_archives import revalidate_filter_source_scope
    from data_agent.agent.publication.source_scope import project_filter_claim_subject
    loop, cfg, source, mean = _native_describe(engine)
    proof = mean['target']['source_scope']
    selected = project_filter_claim_subject(mean, _scope('original', WINDOW), {'original': proof['source_data_identity']})
    assert revalidate_filter_source_scope(selected) == proof
    if fault == 'source_bytes':
        source.write_bytes(source.read_bytes() + b'\n')
    elif fault == 'producer_bytes':
        detail = cfg.sessions_resolved / loop.session_id / mean['target']['source_scope']['producer_detail_ref']['path']
        detail.write_bytes(detail.read_bytes() + b'\n')
    if fault == 'foreign_session':
        from data_agent.agent.context import get_current_context
        original_owner=get_current_context()
        original_scope=loop.context.workspace_scope
        original_identity=loop.context.workspace._publication_data_identity('original')
        def foreign_read():
            other=AgentLoop(client=object(),auxiliary_llm_client=object(),session_id='foreign_filter_scope')
            with use_agent_context(other.context), pytest.raises(ContractError) as rejected:
                revalidate_filter_source_scope(selected)
            return rejected.value,other.context
        refused,foreign_owner=Context().run(foreign_read)
        assert get_current_context() is original_owner is loop.context
        assert loop.context.workspace_scope==original_scope and original_scope.phase=='execution'
        assert loop.context.workspace._publication_data_identity('original')==original_identity
        # Independent host invocation does not weaken the original hot guard.
        with pytest.raises(PermissionError,match='workspace_context_mutation'):
            with use_agent_context(foreign_owner):pass
        assert get_current_context() is original_owner
    else:
        with pytest.raises(ContractError) as rejected:
            revalidate_filter_source_scope(selected)
        refused=rejected.value
    assert refused.code == 'filter_scope_current'
    if fault == 'producer_bytes':
        with pytest.raises(ContractError) as child_rejected:
            revalidate_filter_source_scope(mean)
        assert child_rejected.value.code == 'result_file_digest'


def test_actual_parent_source_transaction_does_not_revoke_child_whole_table_facts(engine):
    from io import BytesIO
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.publication.source_scope import project_filter_claim_subject
    from data_agent.agent.publication.source_archives import revalidate_filter_source_scope
    from data_agent.web.app import create_app
    from data_agent.session.uploads import bind_uploads_to_session, stage_bound_uploads
    loop, cfg, _, mean = _native_describe(engine)
    proof = mean['target']['source_scope']
    selected = project_filter_claim_subject(mean, _scope('original', WINDOW), {'original': proof['source_data_identity']})
    new_source = cfg.workspace_resolved / 'inbox' / 'literal-new.csv'
    frame = _frame()
    frame['amount'] += 1
    new_source.write_text(frame.to_csv(index=False), encoding='utf-8')
    with create_app().test_client() as http:
        uploaded = http.post('/api/upload', data={'file': (BytesIO(new_source.read_bytes()), new_source.name)})
    assert uploaded.status_code == 200
    ticket, = bind_uploads_to_session(loop.session_id, [uploaded.get_json()])
    stage_bound_uploads(loop, [ticket])
    _, ((rid, loaded), (replaced_id, replaced)) = _run_filter_actions(loop,
        '同一original业务改用literal-new.csv，保留实际旧子表的原始记录。', [
            ('reload_data', {'source': 'upload:' + ticket.upload_id, 'name': 'original'}),
            ('replace_current_analysis_source', {'data': 'original', 'replacement': 'original'})],
        authorization_author=FixedAuthorizationClient(permitted=('reload_data','replace_current_analysis_source')))
    assert rid and loaded.get('status') == 'loaded', loaded
    assert replaced_id and replaced.get('status') == 'source_replaced', replaced
    assert loop.context.workspace._publication_data_identity('original') != proof['source_data_identity']
    assert loop.context.workspace._publication_data_identity('native_child') == proof['child_data_identity']
    assert revalidate_filter_source_scope(mean) is None  # Only its real child/describe fresh proof.
    with pytest.raises(ContractError) as rejected:
        revalidate_filter_source_scope(selected)
    assert rejected.value.code == 'filter_scope_current'


def test_actual_filter_proof_cold_owner_rechecks_originals_without_a_hot_context(engine):
    from data_agent.agent.context import use_agent_context, get_current_context
    from data_agent.web.agent_manager import AgentManager
    from data_agent.agent.publication.source_archives import revalidate_filter_source_scope
    from data_agent.agent.publication.source_scope import project_filter_claim_subject
    loop, _, _, mean = _native_describe(engine)
    proof = mean['target']['source_scope']
    selected = project_filter_claim_subject(mean, _scope('original', WINDOW), {'original': proof['source_data_identity']})
    parent = get_current_context()

    def cold_read():
        manager = AgentManager(client_factory=lambda **_: object(), auxiliary_client_factory=object)
        cold = manager.get_or_create(session_id=loop.session_id)
        assert cold is not loop
        with use_agent_context(cold.context):
            return revalidate_filter_source_scope(selected)

    assert Context().run(cold_read) == mean['target']['source_scope']
    assert get_current_context() is parent


def test_filter_original_source_reader_rejects_foreign_session_same_bytes(engine,monkeypatch):
    import hashlib
    from data_agent.tools import data_io
    from data_agent.agent.publication.source_scope import project_filter_claim_subject
    from data_agent.agent.publication.source_archives import revalidate_filter_source_scope
    from data_agent.agent.context import get_current_context
    loop,cfg,source,mean=_native_describe(engine)
    proof=mean['target']['source_scope']
    selected=project_filter_claim_subject(mean,_scope('original',WINDOW),{'original':proof['source_data_identity']})
    original_owner=get_current_context()
    original_scope=loop.context.workspace_scope
    original_resolve=data_io._resolve_source
    observed=[]
    def observe(source_ref):
        observed.append(str(source_ref))
        return original_resolve(source_ref)
    monkeypatch.setattr(data_io,'_resolve_source',observe)
    # A real fresh parent-window proof must traverse the original data-source
    # reader. The native source/child/condition/frames are not replaced.
    assert revalidate_filter_source_scope(selected)==proof
    assert str(source) in observed
    foreign=cfg.sessions_resolved/'foreign_source_owner'/'uploads'/'same-byte-ticket'/'same.csv'
    foreign.parent.mkdir(parents=True,exist_ok=True)
    foreign.write_bytes(source.read_bytes())
    assert hashlib.sha256(foreign.read_bytes()).digest()==hashlib.sha256(source.read_bytes()).digest()
    # Exact source-owner refusal, not a substituted proof.session mismatch or
    # a metadata write attempted outside the actual current task scope.
    with pytest.raises(ValueError,match='Artifact belongs to another session'):
        data_io._resolve_source(str(foreign))
    assert observed[-1]==str(foreign)
    assert get_current_context() is original_owner is loop.context
    assert loop.context.workspace_scope==original_scope
    assert revalidate_filter_source_scope(selected)==proof


class _ProductViewEvidence:
    """Test-local observations of delegated owners, never a completion ledger."""

    def __init__(self, tmp_path, session_id):
        self.directory = tmp_path / 'product_view_observations'
        self.directory.mkdir(exist_ok=True)
        self.session_id = session_id
        self.events = []

    def save(self, stage, **actual):
        value = {'stage': stage, 'session_id': self.session_id, **deepcopy(actual)}
        self.events.append(value)
        def encode_observation(item):
            if isinstance(item, (set, frozenset)):
                return {'python_type': type(item).__name__, 'items': sorted(item, key=repr)}
            return str(item)
        with (self.directory / ('%04d-' % len(self.events) + stage + '.json')).open('x', encoding='utf-8') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2, default=encode_observation)
            stream.write('\n')

    def delegate(self, monkeypatch):
        """Keep every real return/error; observe the actual call, not a replay."""
        from data_agent.agent.publication import native, runtime, facts, turns
        from data_agent.agent.publication import deliveries
        from data_agent.agent import artifact_refs
        from contextlib import contextmanager
        from contextvars import Context
        from data_agent.agent.context import get_current_context, use_agent_context

        selector = turns.selected_baseline_metadata
        assert not hasattr(turns,'current_baseline_metadata_selection')
        assert not hasattr(turns,'current_baseline_metadata_owner')
        # Recorder association only; never an input to production readers.
        observed_selection = [None]
        def current_selection():return deepcopy(observed_selection[0])

        @contextmanager
        def selected(*args, **kwargs):
            previous = current_selection()
            before = len(self.events)
            try:
                with selector(*args, **kwargs) as value:
                    actual = value
                    observed_selection[0] = deepcopy(value)
                    assert actual is not None, 'Only a genuine selected frame creates metadata association.'
                    ctx = get_current_context()
                    def isolated():
                        with use_agent_context(ctx):
                            assert not hasattr(turns,'current_baseline_metadata_selection')
                            return None
                    other_selection = Context().run(isolated)
                    assert other_selection is None, 'Explicit input creates no context-local selection capability.'
                    self.save('selector-enter', selection=actual, previous=previous, other_context_selection=other_selection)
                    yield value
            finally:
                observed_selection[0] = previous
                restored = current_selection()
                self.save('selector-exit', selection=restored, previous=previous, delegated_stages=[e['stage'] for e in self.events[before:]])
                assert restored == previous, 'Success and failure must restore the original context-local selector.'
        monkeypatch.setattr(turns, 'selected_baseline_metadata', selected)

        original_begin = _owner_data_agent_agent_publication_source_archives.begin_collect_read_proof
        def begin_proof(*args, **kwargs):
            proof = original_begin(*args, **kwargs)
            self.save('proof-begin', proof_id=id(proof), selection=kwargs['metadata_selection'])
            if kwargs['metadata_selection'] is not None and not getattr(self,'scope_conflict_checked',False):
                from data_agent.agent.publication.contracts import ContractError,encode
                self.scope_conflict_checked=True
                changed=deepcopy(kwargs['metadata_selection'])
                changed['answer_ref']['sha256']='sha256:'+'f'*64
                before=encode(vars(proof._state))
                for consumer,invoke in (
                    ('hydrate',lambda:_owner_data_agent_agent_publication_source_archives.hydrate_refs(
                        [],read_proof=proof,metadata_selection=changed)),
                    ('member',lambda:_owner_data_agent_agent_publication_source_archives.trust_delivery_gap(
                        proof._state,{'kind':'measurement','scope':{'datasets':[],'quantity':'sum'}},
                        read_proof=proof,metadata_selection=changed))):
                    with pytest.raises(ContractError) as refused:invoke()
                    assert refused.value.code=='source_metadata_scope'
                    self.save('scope-mismatch-refused',consumer=consumer,code=refused.value.code,
                              original=kwargs['metadata_selection'],changed=changed)
                assert encode(vars(proof._state))==before
            return proof
        monkeypatch.setattr(_owner_data_agent_agent_publication_source_archives, 'begin_collect_read_proof', begin_proof)

        for proof_method in ('finish', 'close'):
            original_proof = getattr(_owner_data_agent_agent_publication_source_archives._CollectTrustReadProof, proof_method)
            def proof_call(proof, *args, _name=proof_method, _original=original_proof, **kwargs):
                selected_before = deepcopy(proof._metadata_selection)
                result = _original(proof, *args, **kwargs)
                self.save('proof-' + _name, proof_id=id(proof), selection=selected_before, result=result,
                          closed=proof._closed, cache_entries=len(proof._cache), groups=len(proof._groups),
                          anchor_present=proof._anchor is not None)
                if _name == 'close':
                    assert proof._closed and not proof._cache and not proof._groups and proof._anchor is None
                    assert proof._metadata_selection is None
                return result
            monkeypatch.setattr(_owner_data_agent_agent_publication_source_archives._CollectTrustReadProof, proof_method, proof_call)

        capture = turns.RequestFrame.capture.__func__

        def issued(cls, *args, **kwargs):
            frame = capture(cls, *args, **kwargs)
            self.save('issued-frame', frame=vars(frame))
            return frame

        monkeypatch.setattr(turns.RequestFrame, 'capture', classmethod(issued))
        for module, name in [(_owner_data_agent_agent_publication_snapshots, 'snapshot_for_turn'),
                             (_owner_data_agent_agent_publication_products, 'collect_products'),
                             (deliveries, 'project_deliveries'),
                             (_owner_data_agent_agent_publication_answer_source, '_baseline_expected_views'),
                             (_owner_data_agent_agent_publication_answer_source, 'source_context'),
                             (_owner_data_agent_agent_publication_source_archives, '_hydrate_current_trust_ref'),
                             (_owner_data_agent_agent_publication_answer_source, '_baseline_product_views'),
                             (accepted_answer_owner, '_snapshot_current_identities'),
                             (accepted_answer_owner, '_claim_current_identities'),
                             (_owner_data_agent_agent_publication_facts, '_filter_historical_producer_receipts'),
                             (_owner_data_agent_agent_publication_source_archives, 'revalidate_filter_source_scope'),
                             (native, 'load_receipt_result'),
                             (runtime, 'load_receipt_result'),
                             (facts, 'load_receipt_result'),
                             (facts, '_load_receipt_result_originals'),
                             (accepted_answer_owner, 'read_answer')]:
            original = getattr(module, name)

            def observed(*args, _original=original, _name=name, **kwargs):
                # loop/state objects are not serialized as invented evidence.
                inputs = [arg for arg in args if isinstance(arg, (dict, list, str, int, type(None)))]
                observed_kwargs = dict(kwargs)
                for key in ('reads', 'answer_reads'):
                    if observed_kwargs.get(key) is not None:
                        scope = observed_kwargs[key]
                        observed_kwargs[key] = {'scope_id': id(scope),
                            'entries': {name: len(rows) for name, rows in scope.items()}}
                if observed_kwargs.get('receipt_originals') is not None:
                    observed_kwargs['receipt_originals'] = list(observed_kwargs['receipt_originals'])
                if (previous := observed_kwargs.get('previous_read')) is not None:
                    observed_kwargs['previous_read'] = {
                        'snapshot_digest': previous.snapshot.digest, 'history_sha256': previous.history.sha256}
                try:
                    result = _original(*args, **kwargs)
                except Exception as error:
                    self.save(_name + '-error', inputs=inputs, kwargs=observed_kwargs,
                              code=getattr(error, 'code', None), path=getattr(error, 'path', None),
                              selected_metadata=current_selection(), error_type=type(error).__name__, detail=str(error))
                    raise
                value = result.as_dict() if hasattr(result, 'as_dict') else result
                if _name == 'load_receipt_result':
                    # Exact raw detail refs already retain the full payload;
                    # repeated readers need arrival/digest evidence only.
                    value = {'receipt_id': result[1]['id'], 'detail_ref': result[1]['detail_ref'], 'binding': result[3]}
                elif _name == '_load_receipt_result_originals':
                    value = {'receipt_id': result[1]['id'], 'detail_ref': result[1]['detail_ref'],
                             'actual_raw_sha256': __import__('hashlib').sha256(result[3]).hexdigest()}
                self.save(_name + '-return', inputs=inputs, kwargs=observed_kwargs,
                          selected_metadata=current_selection(), result=value)
                return result

            monkeypatch.setattr(module, name, observed)


def _contains_projection_key(value):
    if isinstance(value,dict):
        return 'current_use_views' in value or any(_contains_projection_key(child) for child in value.values())
    return isinstance(value,list) and any(_contains_projection_key(child) for child in value)


class _LiteralProductViewMain:
    """One typed response using only the actual public slots and descriptors."""

    def __init__(self, *, dataset=None, parameters=None, baseline_answer_id=None, table=False):
        self.dataset, self.parameters = dataset, deepcopy(parameters)
        self.table = table
        self.baseline_answer_id = baseline_answer_id
        self.public_views = []

    def chat(self, messages, system='', tools=None, **kwargs):
        from data_agent.llm.client import Response, ToolCall
        from tests.support.execution_authorization import is_authorization_request
        assert not is_authorization_request(tools), 'The main author cannot authorize itself.'
        assert not is_publication_review(system), 'The main author cannot review itself.'
        view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
        self.public_views.append(deepcopy(view))
        assert not _contains_projection_key(view)
        if self.baseline_answer_id is not None:
            # The fixture's explicit prior-answer choice must still be offered
            # by this actual response; identity knowledge supplies no product.
            candidates = [answer for answer in view['reusable_answers'] if answer['answer_id'] == self.baseline_answer_id]
            assert len(candidates) == 1, ('Exact chosen saved answer must be offered', self.baseline_answer_id)
            slots = [slot for slot, aid in view['answer_slots'].items() if aid == candidates[0]['answer_id']]
            assert len(slots) == 1
            return rewrite_response(view, source_answer=slots[0], audience='plain', scope='turn', content=[], call_id='view-exact-saved-rewrite')
        selected = []
        for slot, product in model_product_slots(view).items():
            target = product.get('target', {})
            if product['kind'] != 'claim':
                continue
            if self.table:
                wanted = (target.get('tool') == 'transform_data' and
                          target.get('business_product', {}).get('parameters', {}).get('transform_output') == 'measurement_records')
            else:
                wanted = (target.get('dataset') == self.dataset and target.get('statistic') == 'mean'
                          and target.get('metric') == 'amount'
                          and target.get('business_product', {}).get('parameters', {}) == self.parameters)
            if wanted:
                selected.append(slot)
        assert len(selected) == 1, ('One exact public product is required', selected, model_product_slots(view))
        return Response(tool_calls=[ToolCall('view-normal-submit', 'submit_answer', {'content': [], 'products': selected})])


class _LiteralMeanViewReview:
    """Independent fixed30/scope oracle; no main, state or raw-reader access."""

    def __init__(self, dataset, parameters, originals, *, answer_id=None):
        self.dataset, self.parameters = dataset, deepcopy(parameters)
        self.originals = tuple(originals)
        self.answer_id = answer_id
        self.audit_requests = []
        self.authorization_requests = []

    def chat_once(self, messages, system='', response_format=None, **kwargs):
        assert response_format == {'type': 'json_object'}
        return self.chat(messages, system=system, **kwargs)
    def chat(self, messages, system='', tools=None, **kwargs):
        from tests.support.execution_authorization import is_authorization_request, authorization_response
        from data_agent.llm.client import Response
        request = decode_review_request(messages)
        if is_authorization_request(tools):
            self.authorization_requests.append(deepcopy(request))
            if proposed := request.get('proposed_rewrite'):
                assert proposed['answer_ref']['answer_id'] == self.answer_id
            return authorization_response(request, permitted=(), answer_id=self.answer_id)
        assert is_publication_review(system)
        self.audit_requests.append(deepcopy(request))
        assert not _contains_projection_key(request)
        by_id = {claim['id']: claim for claim in request['claims']}
        decisions = {}
        for slot, part in request['parts'].items():
            if part['kind'] == 'style':
                assert part['style']['style'] == 'plain' and part['style']['scope'] == 'turn'
                assert part['style']['source_answer_id'] == self.answer_id
            else:
                assert part['kind'] == 'request' and part['text'] in self.originals, part
                claims = [by_id[product['source']] for ref in part['products']
                          if (product := request['products'][ref])['kind'] == 'claim']
                mean, = [claim for claim in claims if claim['dataset'] == self.dataset and claim['label'] == 'amount：mean']
                assert mean['value'] == 30 and mean['source_versions']
            decisions[slot] = {'disposition': 'accept',
                'reason': 'The independent fixed input contains six amount=30 rows in the closed window.'}
        return Response(text=json.dumps({'command': 'submit_review', 'decisions': decisions}))


def _issue_real_product_view_response(loop, main, reviewer, observations):
    """The actual provider-request/frame binder, with separate offline authors."""
    loop.client, loop.auxiliary_llm_client = main, reviewer
    assert main is not reviewer
    events = list(loop._model_round(1, streaming=False))
    observations.save('actual-model-round', events=[{k: v for k, v in e.items() if k != 'response'} for e in events],
                      main_public_views=main.public_views, auxiliary_inputs=reviewer.audit_requests)
    failures = [e for e in events if e['type'] == '_round_failure']
    assert not failures, failures
    responses = [e['response'] for e in events if e['type'] == '_response']
    assert len(responses) == 1
    frame = responses[0].request_frame
    observations.save('bound-main-response', frame=vars(frame),
                      calls=[{'name': c.name, 'arguments': c.arguments} for c in responses[0].tool_calls])
    return responses[0]


def _publish_real_product_view(loop, cfg, main, reviewer, observations, *, commit_now=True,
                               expected_audit='reviewed'):
    from data_agent.agent.publication import runtime, turns
    response = _issue_real_product_view_response(loop, main, reviewer, observations)
    if main.baseline_answer_id is not None:
        from copy import copy
        from data_agent.llm.client import ToolCall
        from data_agent.agent.publication.contracts import ContractError
        view = main.public_views[-1]
        slot = response.tool_calls[0].arguments['source_answer']
        offered = response.request_frame.answer_baseline(loop, slot)
        ordinary = {p['ref'] for p in model_product_slots(view).values()}
        sealed_only = [p['ref'] for p in offered['published_products'] if p['kind'] == 'claim' and p['ref'] not in ordinary]
        if sealed_only:
            bad = copy(response)
            bad.tool_calls = [ToolCall('sealed-ref-is-not-normal-slot', 'submit_answer', {'content': [], 'products': ['product_999999']})]
            original_requirements = deepcopy(loop.context.analysis_state.answer_requirements)
            with pytest.raises(ContractError) as denied:
                turns.prepare_terminal_draft(loop, bad)
            assert denied.value.code == 'request_product_slot'
            assert loop.context.analysis_state.answer_requirements == original_requirements
            observations.save('ordinary-submit-cannot-borrow-sealed-reference', code=denied.value.code, ref=sealed_only[0], normal_slots=model_product_slots(view), attempted_slot='product_999999')
    prepared = turns.prepare_terminal_draft(loop, response)
    observations.save('prepared-terminal', draft=prepared.as_dict())
    if main.baseline_answer_id is not None:
        assert not hasattr(turns,'current_baseline_metadata_selection'), 'No implicit response capability survives admission.'
        registered = loop.context.publication_read.metadata_selection
        assert registered is not None and registered['selection_kind'] == 'registered'
        observations.save('postaccept-registered-metadata-owner', owner=registered)
    body, error = runtime.publish(loop, prepared)
    answer = deepcopy(loop._accepted_answer)
    observations.save('actual-publication', answer=answer, review_inputs=reviewer.audit_requests,
                      main_public_views=main.public_views, error=error)
    assert error is None and body == answer['body']
    assert answer['audit_status'] == expected_audit
    assert len(reviewer.audit_requests) == (1 if expected_audit == 'reviewed' else 0)
    if validator := getattr(reviewer,'verify_saved_product',None):
        validator(answer)
    else:
        mean = _retained_mean(answer)
        assert mean['target']['dataset'] == reviewer.dataset and mean['value'] == 30
        assert mean['target']['business_product']['parameters'] == reviewer.parameters
        source = mean['target']['source_scope']
        assert source['source_dataset'] == 'original' and source['child_dataset'] == 'native_child'
        assert source['parameters'] == WINDOW and source['inclusive_lower'] and source['inclusive_upper']
        from data_agent.agent.publication.answer_source import accepted_product_detail_paths
        actual=accepted_product_detail_paths(answer,'claim',mean['id'])
        for path in (['target','source_scope','parameters','start_date'],
                     ['target','source_scope','parameters','end_date'],
                     ['target','source_scope','parameters','filters','date_column']):
            assert path in actual
        assert '原筛选方法闭区间' in answer['body']
        assert '2026-09-07' in answer['body'] and '2026-09-12' in answer['body']
    if not commit_now:
        return answer, prepared
    from uuid import uuid4
    notice = runtime.commit(loop, {'role': 'assistant', 'reply_id': uuid4().hex}, body)
    observations.save('actual-commit', notice=notice, registered_refs=loop.context.analysis_state.accepted_answers)
    assert notice is None, notice
    reference = deepcopy(loop.context.analysis_state.accepted_answers[-1])
    saved = accepted_answer_owner.read_answer(loop.session_id, reference)
    raw = (cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes()
    observations.save('durable-exact-answer', reference=reference, answer=saved,
                      raw_sha256=__import__('hashlib').sha256(raw).hexdigest())
    assert saved == answer
    return reference, saved, raw


def _confirm_real_product_scope(loop, scope, observations):
    """The original visible card, exact durable user choice and Store replay."""
    from data_agent.agent.request_requirements import load_confirmed_scope_requirements
    from data_agent.session.history import load_canonical_history
    from tests.support.publication_runtime import kernel_request_frame, native_tool_receipt
    frame = kernel_request_frame(loop, ['ask_user_question'])
    original = json.loads(frame.request_source_json)['message_ref']
    proposal = {'results': [{'source_ref': original, 'meaning': '本原请求明确要求的原范围结果',
                             'scope': deepcopy(scope)}], 'explicit_limit_refs': [original]}
    receipt, active = native_tool_receipt(loop,'automatic','ask_user_question',
        {'necessary_scope':json.dumps(proposal,ensure_ascii=False)})
    assert not receipt and active['status']=='suspended',active
    frame=loop._active_request_frame
    observations.save('actual-suspended-card', workspace_scope=vars(loop.context.workspace_scope),
                      requirements=loop.context.analysis_state.answer_requirements,
                      actual_receipts=loop.context.analysis_state.tool_receipts, active=active)
    service = confirmation_runtime.confirmation_service(loop)
    record = service.respond(session_id=loop.session_id, confirmation_id=active['confirmation_id'],
        expected_version=active['version'], idempotency_key='product-view-' + active['confirmation_id'],
        answer='confirm_scope')
    effective = load_confirmed_scope_requirements(loop.context.analysis_state, load_canonical_history(loop.session_id))
    owner = next(r for r in effective if r['id'] == record.resolution_params['necessary_scope']['requirement_id'])
    observations.save('actual-selected-scope', proposal=proposal, frame=vars(frame), record=record.to_dict(), owner=owner)
    assert record.spec_version == 'necessary_scope.v2' and record.response == 'confirm_scope'
    assert owner['confirmed_necessary_scope']['confirmation_id'] == record.confirmation_id
    assert len(owner['necessary_deliveries']) == 1 and owner['necessary_deliveries'][0]['scope'] == scope
    return owner


_VIEW_CHILD_ORIGINAL = '按2026-09-07至12筛选真实original为native_child，报告子表全表amount均值。'
_VIEW_PARENT_ORIGINAL = '继续同一业务；交付original在2026-09-07至12闭区间的amount均值。'


def _real_dual_subject_baselines(engine, observations):
    """Real native child A, then another canonical owner B in the SAME business."""
    from tests.support.publication_runtime import native_operation_request, native_tool_receipt
    from data_agent.agent.publication.native import resolve_native_products
    loop, cfg = engine
    file = cfg.workspace_resolved / 'inbox' / 'product-view-original.csv'
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(_frame().to_csv(index=False), encoding='utf-8')
    import csv
    from decimal import Decimal
    with file.open(encoding='utf-8', newline='') as stream:
        original_rows = list(csv.DictReader(stream))
    observations.save('frozen-independent-input', rows=original_rows, full_mean=20, last6_mean=30)
    assert len(original_rows) == 12 and [Decimal(r['amount']) for r in original_rows] == [10] * 6 + [30] * 6
    assert sum(Decimal(r['amount']) for r in original_rows) / Decimal(12) == 20
    from data_agent.llm.client import ToolCall
    actions = [('load_data', {'source': str(file), 'name': 'original'}),
               ('start_analysis', {'datasets': ['original']}),
               ('transform_data', {'name': 'original', 'operation': 'filter',
                                    'condition': CONDITION, 'save_as': 'native_child'}),
               ('describe_dataset', {'name': 'native_child', 'record_count': True, 'sum_columns': ['amount']})]
    author=FixedAuthorizationClient(permitted=('load_data','start_analysis','transform_data','describe_dataset'),
        files=[{'path':str(file.resolve()),'sha256':'sha256:'+sha256(file.read_bytes()).hexdigest()}])
    root_a, results = _run_filter_actions(loop, _VIEW_CHILD_ORIGINAL, actions, authorization_author=author)
    for (tool, arguments), (rid, result) in zip(actions, results):
        observations.save('actual-native-' + tool, receipt_id=rid, arguments=arguments, result=result)
        assert rid and 'error' not in result, result
    claims = resolve_native_products(session_id=loop.session_id, receipt_id=rid)[0]
    native_mean, = [c for c in claims if c['target'].get('statistic') == 'mean' and c['target'].get('metric') == 'amount']
    observations.save('fresh-native-child', claim=native_mean)
    assert native_mean['value'] == 30 and native_mean['target']['dataset'] == 'native_child'
    assert native_mean['target']['business_product']['parameters'] == {}
    reviewer_a = _LiteralMeanViewReview('native_child', {}, (_VIEW_CHILD_ORIGINAL,))
    child = _publish_real_product_view(loop, cfg, _LiteralProductViewMain(dataset='native_child', parameters={}), reviewer_a, observations)
    root_b = native_operation_request(loop, _VIEW_PARENT_ORIGINAL, ['continue_analysis', 'ask_user_question'])
    from tests.support.execution_authorization import authorize_existing_request
    authorize_existing_request(loop,permitted=('continue_analysis','ask_user_question'),
        source_refs=('original','native_child'),proposed=[ToolCall('continue_proposal','continue_analysis',{}),
            ToolCall('scope_card_permission','ask_user_question',{})])
    continued, result = native_tool_receipt(loop, 'automatic', 'continue_analysis', {})
    observations.save('actual-continue-parent-owner', receipt_id=continued, result=result, root=root_b)
    assert continued and result['status'] == 'continued'
    assert root_b['id'] != root_a['id'] and root_b['business_requirement_id'] == root_a['id']
    selected = _confirm_real_product_scope(loop, _scope('original', WINDOW), observations)
    before = deepcopy(loop.context.analysis_state.tool_receipts)
    reviewer_b = _LiteralMeanViewReview('original', WINDOW, (_VIEW_CHILD_ORIGINAL, _VIEW_PARENT_ORIGINAL))
    parent = _publish_real_product_view(loop, cfg, _LiteralProductViewMain(dataset='original', parameters=WINDOW),
                                       reviewer_b, observations, expected_audit='reviewed')
    reviewed,=reviewer_b.audit_requests
    assert {p['text'] for p in reviewed['parts'].values() if p['kind']=='request'}=={_VIEW_CHILD_ORIGINAL,_VIEW_PARENT_ORIGINAL}
    assert all(row['status'] == 'answered' for row in parent[1]['requirement_outcomes'])
    assert loop.context.analysis_state.tool_receipts == before, 'Parent view cannot reexecute the original mean.'
    host = _owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop).as_dict()
    observations.save('genuine-dual-baselines', child_ref=child[0], child=child[1], parent_ref=parent[0], parent=parent[1],
                      parent_need=selected, host=host)
    return {'loop': loop, 'cfg': cfg, 'source': file, 'native_mean': native_mean, 'child': child, 'parent': parent,
            'root_a': deepcopy(root_a), 'root_b': deepcopy(root_b), 'parent_owner': selected}


def _retained_mean(answer):
    accepted = {t['ref'] for t in answer['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted'}
    means = [c for c in answer['source_snapshot']['claims'] if c['id'] in accepted
             and c['target'].get('statistic') == 'mean' and c['target'].get('metric') == 'amount']
    assert len(means) == 1
    return means[0]


def test_one_native_fact_keeps_two_real_baseline_subjects_without_retargeting(engine, monkeypatch, tmp_path):
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.contracts import ContractError
    from tests.support.publication_runtime import native_operation_request
    loop, cfg = engine
    observations = _ProductViewEvidence(tmp_path, loop.session_id)
    observations.delegate(monkeypatch)
    try:
        case = _real_dual_subject_baselines(engine, observations)
    except BaseException as error:
        observations.save('dual-baseline-construction-failed', failed='offer_two_real_baselines',
                          blocked=['select_child_baseline', 'select_parent_baseline'], error_type=type(error).__name__, error=str(error))
        raise
    child, parent = case['child'], case['parent']
    child_mean, parent_mean = _retained_mean(child[1]), _retained_mean(parent[1])
    assert child_mean['id'] == parent_mean['id'] == case['native_mean']['id']
    assert child_mean['value'] == parent_mean['value'] == 30
    assert child_mean['basis_refs'] == parent_mean['basis_refs']
    assert child_mean['target']['source_scope'] == parent_mean['target']['source_scope']
    assert child_mean['target']['dataset'] == child_mean['scope']['dataset'] == 'native_child'
    assert parent_mean['target']['dataset'] == parent_mean['scope']['dataset'] == 'original'
    assert child_mean['target']['business_product']['parameters'] == {}
    assert parent_mean['target']['business_product']['parameters'] == WINDOW
    assert child_mean['scope'] == case['native_mean']['scope'], 'Child time_scope must come from fresh native base.'
    assert case['root_b']['id'] not in {r['id'] for r in child[1]['source_snapshot']['requirements']}
    # The current producer must write its explicit use inventory. No older
    # snapshot inference is retained for either parent or child products.
    assert child[1]['source_snapshot']['current_use_views'] == []
    for actual in (child, parent):
        missing = deepcopy(actual[1]['source_snapshot'])
        missing.pop('current_use_views')
        with pytest.raises(KeyError, match='current_use_views'):
            accepted_answer_owner._snapshot_current_identities(missing)
    for original in (child, parent):
        assert accepted_answer_owner.read_answer(loop.session_id, original[0]) == original[1]
        assert (cfg.sessions_resolved / loop.session_id / original[0]['path']).read_bytes() == original[2]
    before = deepcopy(loop.context.analysis_state.tool_receipts)
    for subject, dataset, parameters in [('child_self', 'native_child', {}), ('parent_window', 'original', WINDOW)]:
        text = '仅改写原' + subject + '答案，保持amount均值、精确范围和限制。'
        native_operation_request(loop, text, [])
        aid = (child if subject == 'child_self' else parent)[0]['answer_id']
        main = _LiteralProductViewMain(baseline_answer_id=aid)
        reviewer = _LiteralMeanViewReview(dataset, parameters, (_VIEW_CHILD_ORIGINAL, _VIEW_PARENT_ORIGINAL, text), answer_id=aid)
        reference, answer, _ = _publish_real_product_view(loop, cfg, main, reviewer, observations)
        view = main.public_views[0]
        canonical = {b['answer_id']:b for b in _owner_data_agent_agent_publication_answer_source.answer_baselines(loop)}
        assert all(b['content_sha256'] == canonical[b['answer_id']]['content_sha256']
                   for b in view['reusable_answers'])
        assert all('requirements' not in b and 'published_products' not in b for b in view['reusable_answers'])
        assert 'same_payload_requirement_v1' not in runtime.encode(answer)
        assert 'same_payload_requirement_v1' not in runtime.encode(reviewer.audit_requests)
        assert {child[0]['answer_id'], parent[0]['answer_id']} <= {b['answer_id'] for b in view['reusable_answers']}
        exact = [canonical[original[0]['answer_id']] for original in (child, parent)]
        descriptions = [p['subject'] for b in exact for p in b['published_products']
                        if p['kind'] == 'claim' and p['ref'] == child_mean['id']]
        assert {s['kind'] for s in descriptions} == {'child_self', 'parent_window'}
        assert all(set(s) == {'kind', 'dataset', 'parent', 'child', 'metrics', 'quantity', 'parameters'} for s in descriptions)
        assert not any(p['id'] == child_mean['id'] for p in view.get('reusable_products', [])), 'No flat arbitrary winner.'
        selected = _retained_mean(answer)
        assert selected['id'] == child_mean['id'] and selected['value'] == 30
        assert selected['scope']['dataset'] == selected['target']['dataset'] == dataset
        assert selected['target']['business_product']['parameters'] == parameters
        if subject == 'child_self':
            assert selected == child_mean
            rid = case['root_b']['id']
            original_b, = [r for r in parent[1]['source_snapshot']['requirements'] if r['id'] == rid]
            retained_b, = [r for r in answer['source_snapshot']['requirements'] if r['id'] == rid]
            assert retained_b['source_request'] == original_b['source_request'] == case['root_b']['original_text']
            assert retained_b['required_delivery_contracts'] == original_b['required_delivery_contracts']
            use, = [u for u in answer['source_snapshot']['current_use_views'] if u['requirement_id'] == rid]
            assert use['delivery_id'] == original_b['required_delivery_contracts'][0]['id']
            assert use['ref'] == child_mean['id'] and use['scope'] == parent_mean['scope']
            assert use['subject']['kind'] == 'parent_window' and use['subject']['parameters'] == WINDOW
            assert use['subject_data_identities'] == parent_mean['target']['subject_data_identities']
            assert use['view_sha256'] == runtime.digest(runtime.encode(parent_mean))
            outcome = next(o for o in answer['requirement_outcomes'] if o['requirement_id'] == rid)
            assert outcome['status'] == 'answered', 'B retains its own actual prior delivery; A supplies no new permission.'
        else:
            assert selected == parent_mean
        assert loop.context.analysis_state.tool_receipts == before
        for original in (child, parent):
            assert accepted_answer_owner.read_answer(loop.session_id, original[0]) == original[1]
            assert (cfg.sessions_resolved / loop.session_id / original[0]['path']).read_bytes() == original[2]
        observations.save('selected-' + subject, reference=reference, answer=answer,
                          public_main=view, public_review=reviewer.audit_requests)
        if subject == 'parent_window':
            from data_agent.web.app import create_app
            from data_agent.web.agent_manager import AgentManager
            from data_agent.session.history import load_session
            cold_app=create_app();cold_app.config['agent_manager']=AgentManager(client_factory=lambda **kw:object())
            def cold_display():
                with cold_app.test_client() as http:
                    response=http.get('/api/sessions/'+loop.session_id)
                    assert response.status_code==200
                    return response.get_json()
            cold=Context().run(cold_display)
            owner,=[m for m in cold['messages'] if m.get('answer_ref')==reference]
            assert owner['content']==answer['body'] and cold_app.config['agent_manager'].get(loop.session_id) is None
            assert Context().run(accepted_answer_owner.read_answer,loop.session_id,reference)==answer
            terminal=next(m for m in load_session(loop.session_id)['messages'] if m.get('answer_ref')==reference)
            assert terminal['content']==answer['body']
            assert 'same_payload_requirement_v1' not in answer['body']
            assert accepted_answer_owner.read_answer(loop.session_id,reference)==answer
            observations.save('exact-baselines-persisted-cold',reference=reference,logical_baselines=exact,cold=cold)


def test_selected_product_view_rejects_real_post_frame_changes_at_their_original_owner(engine, monkeypatch, tmp_path):
    from hashlib import sha256
    from data_agent.agent.publication import runtime, native, turns
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.execution_authorization import require_resolved_reference, require_tool_permission
    from data_agent.agent.publication.contracts import ContractError, digest, encode
    from data_agent.session.history import load_canonical_history
    from tests.support.publication_runtime import native_operation_request
    loop, cfg = engine
    observations = _ProductViewEvidence(tmp_path, loop.session_id)
    observations.delegate(monkeypatch)
    try:
        case = _real_dual_subject_baselines(engine, observations)
    except BaseException as error:
        observations.save('six-case-precondition-failed', blocked=['source_bytes', 'producer_bytes', 'baseline_bytes',
            'new_current_turn', 'actual_method_parameters', 'parent_csv_after_candidate_before_commit'],
            error_type=type(error).__name__, error=str(error))
        raise
    native_mean = case['native_mean']
    source = case['source']
    producer = cfg.sessions_resolved / loop.session_id / native_mean['target']['source_scope']['producer_detail_ref']['path']
    baseline = cfg.sessions_resolved / loop.session_id / case['parent'][0]['path']
    failures = []
    for fault in ('source_bytes', 'producer_bytes', 'baseline_bytes', 'new_current_turn', 'actual_method_parameters'):
        try:
            text = '仅改写原parent_window答案；晚变挑战' + fault + '，保留真实范围与amount均值。'
            native_operation_request(loop, text, [])
            aid = case['parent'][0]['answer_id']
            main = _LiteralProductViewMain(baseline_answer_id=aid)
            reviewer = _LiteralMeanViewReview('original', WINDOW, (_VIEW_CHILD_ORIGINAL, _VIEW_PARENT_ORIGINAL, text), answer_id=aid)
            response = _issue_real_product_view_response(loop, main, reviewer, observations)
            frame = response.request_frame
            slot = response.tool_calls[0].arguments['source_answer']
            assert frame.answer_baseline(loop, slot)['answer_id'] == case['parent'][0]['answer_id']
            if fault == 'source_bytes':
                # Reuse this actually issued two-baseline frame; add no new
                # user/model/tool round to exercise representation and ACL guards.
                from dataclasses import replace
                from data_agent.agent.context import use_agent_context, get_current_context
                from data_agent.agent.loop import AgentLoop
                wire=json.loads(frame.view_json)
                index=next(i for i,b in enumerate(wire['reusable_answers']) if b['answer_id']==case['parent'][0]['answer_id'])
                assert 'requirements' not in wire['reusable_answers'][index]
                selected_baseline,products=frame.answer_baseline(loop,slot,with_products=True)
                assert selected_baseline['content_sha256']==wire['reusable_answers'][index]['content_sha256']
                assert selected_baseline in _owner_data_agent_agent_publication_answer_source.answer_baselines(loop)
                parent_product,=[p for p in products['claim'].values() if p['target'].get('dataset')=='original' and p['target'].get('statistic')=='mean']
                original_owner=get_current_context();original_scope=loop.context.workspace_scope
                def foreign_read():
                    other=AgentLoop(client=object(),auxiliary_llm_client=object(),session_id='foreign_requirement_reference')
                    with use_agent_context(other.context),pytest.raises(ContractError) as denied:
                        _owner_data_agent_agent_publication_source_archives.revalidate_filter_source_scope(parent_product)
                    return denied.value,other.context
                denied,foreign_owner=Context().run(foreign_read)
                assert denied.code=='filter_scope_current'
                assert get_current_context() is original_owner is loop.context and loop.context.workspace_scope==original_scope
                # This exact-rewrite request is idle. The execution-phase
                # replacement refusal is exercised with the same foreign
                # filter reader in test_actual_filter_proof_fresh_fence_rejects_original_changes.
                assert get_current_context() is original_owner
                # The retired compressed-reference wire can no longer be exercised through
                # a production decode; the same obligation now lands at the frame boundary:
                # a tampered offered baseline must be rejected by the actual frame read.
                for invalid, expected_code in (('content_sha256','stale_answer_baseline'),
                        ('turn_id','stale_answer_baseline'), ('foreign_session','stale_answer_baseline'),
                        ('duplicate_answer','answer_baseline')):
                    changed=deepcopy(wire);row=changed['reusable_answers'][index]
                    if invalid=='content_sha256':row['content_sha256']='sha256:'+'f'*64
                    elif invalid=='turn_id':row['turn_id']='reply-forged'
                    elif invalid=='foreign_session':row['session_id']='foreign_session'
                    else:
                        other = next(candidate for candidate in changed['reusable_answers'] if candidate is not row)
                        other['answer_id'] = row['answer_id']
                    with pytest.raises(ContractError) as refused:
                        replace(frame,view_json=encode(changed)).answer_baseline(loop,slot)
                    assert refused.value.code==expected_code
                assert frame.answer_baseline(loop,slot,with_products=True)[0]==selected_baseline
                observations.save('actual-multi-baseline-reference-guards',wire=wire,baseline=selected_baseline,
                    foreign_code=denied.code,original_scope=vars(original_scope))
            assert _owner_data_agent_agent_publication_source_archives.revalidate_filter_source_scope(_retained_mean(case['parent'][1])) == native_mean['target']['source_scope']
            rewrite_arguments=deepcopy(response.tool_calls[0].arguments)
            # Settle the original rewrite C14 before the late mutation using
            # its actual owner, without preparing or reissuing a terminal.
            from data_agent.agent.execution_authorization import authorize_rewrite
            assert authorize_rewrite(loop,frame,rewrite_arguments)==case['parent'][0]
            assert len(reviewer.authorization_requests)==1
            before_events = len(observations.events)
            path = {'source_bytes': source, 'producer_bytes': producer, 'baseline_bytes': baseline}.get(fault)
            raw = path.read_bytes() if path else None
            old_receipts = deepcopy(loop.context.analysis_state.tool_receipts)
            try:
                if path:
                    path.write_bytes(raw + b'\n')
                elif fault == 'new_current_turn':
                    native_operation_request(loop, '新的规范请求：旧响应不得认领本次请求。', [])
                else:
                    actual_step = [row for row in loop.context.analysis_state.tool_receipts
                                   if row['tool_name']=='describe_dataset' and row['arguments'].get('record_count') is True]
                    assert len(actual_step) == 1, 'Use an actual retained current step, never restore the pruned historical filter plan.'
                    actual_step[0]['arguments']['record_count'] = False
                observations.save('fault-' + fault, frame=vars(frame), original_receipts=old_receipts,
                                  current_receipts=loop.context.analysis_state.tool_receipts,
                                  current_requirements=loop.context.analysis_state.answer_requirements,
                                  mutation_path=str(path) if path else None)
                state_before_admission = deepcopy(loop.context.analysis_state.answer_requirements)
                revision_before_admission = loop.context.analysis_state.requirement_revision
                receipts_before = deepcopy(loop.context.analysis_state.tool_receipts)
                answers_before = deepcopy(loop.context.analysis_state.accepted_answers)
                history_at_admission = load_canonical_history(loop.session_id).sha256
                with pytest.raises(ContractError) as rejected:
                    turns.prepare_terminal_draft(loop, response)
                state = loop.context.analysis_state
                expected_revision = revision_before_admission
                if path:
                    # C14 closes its exact request before the business rollback
                    # boundary. Prove that its original decision alone survives.
                    before_root, = [r for r in state_before_admission if r['source_message_ref'] == frame.request_id]
                    after_root, = [r for r in state.answer_requirements if r['id'] == before_root['id']]
                    record = after_root['execution_authorization']
                    assert record == before_root['execution_authorization']
                    assert record['status'] == 'decided' and record['business_scope']['operations']==[]
                    assert record['binding']['request_id'] == frame.request_id
                    assert record['binding']['source_sha256'] == digest(text)
                    requested, = reviewer.authorization_requests
                    arguments = rewrite_arguments
                    assert requested['proposed_rewrite'] == {key: value for key, value in (
                        ('answer_ref', case['parent'][0]), ('audience', arguments['audience']), ('scope', arguments['scope']))}
                    for key in ('request_ref', 'response_ref'):
                        reference = record[key]
                        original = (cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes()
                        assert 'sha256:' + sha256(original).hexdigest() == reference['sha256']
                    require_resolved_reference(loop, case['parent'][0], arguments=arguments)
                    with pytest.raises(ContractError) as wrong_answer:
                        require_resolved_reference(loop, case['child'][0], arguments=arguments)
                    assert wrong_answer.value.code == 'execution_reference_unresolved'
                    # v5 grants this exact AA's formal members; an expression
                    # scope is not a second permission. Actual member-subset
                    # refusal remains in the normal history-selection family.
                    require_resolved_reference(loop,case['parent'][0],arguments=dict(arguments,scope='session'))
                    with pytest.raises(ContractError) as execution:
                        require_tool_permission(loop, 'describe_dataset', {'name': 'original', 'record_count': True})
                    assert execution.value.code == 'execution_not_authorized'
                    before_root['execution_authorization'] = deepcopy(record)
                else:
                    assert len(reviewer.authorization_requests)==1
                assert state.answer_requirements == state_before_admission
                assert state.requirement_revision == expected_revision
                assert state.tool_receipts == receipts_before and state.accepted_answers == answers_before
                assert load_canonical_history(loop.session_id).sha256 == history_at_admission
                durable = load_analysis_state(loop.session_id, loop.context.project_name)
                assert durable.answer_requirements == state_before_admission
                assert durable.requirement_revision == expected_revision
                assert not hasattr(turns,'current_baseline_metadata_selection')
                events = observations.events[before_events:]
                observations.save('refused-' + fault, code=rejected.value.code, path=rejected.value.path, delegated_events=events)
                expected = ('request_frame' if fault == 'new_current_turn' else
                            'stale_answer_baseline')
                assert rejected.value.code == expected
                if fault in {'source_bytes', 'producer_bytes'}:
                    _assert_selected_metadata_cleanup(events, require_proof=False)
                    assert any(e.get('selected_metadata') is not None for e in events if e['stage'].endswith('-error')), ('Guard must actually reject inside the selected association', events)
                if fault == 'source_bytes':
                    assert any(e['stage'] == 'revalidate_filter_source_scope-error' and e['code'] == 'filter_scope_current' for e in events)
                elif fault == 'producer_bytes':
                    assert any(e['stage'] == '_load_receipt_result_originals-error' and e['code'] == 'result_file_digest' for e in events)
                elif fault == 'baseline_bytes':
                    assert any(e['stage'] == 'read_answer-error' and e['code'] == 'answer_digest' for e in events)
                assert not reviewer.audit_requests, 'A rejected selection must not reach publication review.'
            finally:
                if path:
                    path.write_bytes(raw)
                if fault == 'actual_method_parameters':
                    loop.context.analysis_state.tool_receipts = old_receipts
        except Exception as error:
            failures.append({'case': fault, 'error_type': type(error).__name__, 'error': str(error)})
            observations.save('case-failed-' + fault, target='NOT_QUALIFIED', error_type=type(error).__name__, error=str(error))
        else:
            observations.save('case-passed-' + fault, qualified=True)
    try:
        # Sixth case: actual A display plus independently completed same-business B
        # must keep the real parent raw-byte fence. No synthetic dependency field.
        text = '仅改写原child_self答案，保留同业务已交付parent必要项及其原范围。'
        native_operation_request(loop, text, [])
        aid = case['child'][0]['answer_id']
        main = _LiteralProductViewMain(baseline_answer_id=aid)
        reviewer = _LiteralMeanViewReview('native_child', {}, (_VIEW_CHILD_ORIGINAL, _VIEW_PARENT_ORIGINAL, text), answer_id=aid)
        answer, _ = _publish_real_product_view(loop, cfg, main, reviewer, observations, commit_now=False)
        host = answer['source_snapshot']
        observations.save('parent-use-positive-candidate', host=host, parent_owner=case['parent_owner'], parent_answer=case['parent'][1])
        assert _retained_mean(answer) == _retained_mean(case['child'][1])
        assert case['root_b']['id'] in {r['id'] for r in host['requirements']}
        assert next(o for o in answer['requirement_outcomes'] if o['requirement_id'] == case['root_b']['id'])['status'] == 'answered'
        assert host.get('current_use_views'), 'The real fulfilled parent obligation must survive child display.'
        uses = [u for u in host['current_use_views'] if u['requirement_id'] == case['root_b']['id']
                and u['delivery_id'] == case['parent_owner']['necessary_deliveries'][0]['id'] and u['kind'] == 'claim']
        assert len(uses) == 1 and uses[0]['ref'] == native_mean['id']
        assert uses[0]['subject'] == {'kind': 'parent_window', 'dataset': 'original', 'parent': 'original',
            'child': 'native_child', 'metrics': ['amount'], 'quantity': 'mean', 'parameters': WINDOW}
        assert uses[0]['subject_data_identities'] == {'original': native_mean['target']['source_scope']['source_data_identity']}
        assert case['root_b']['id'] not in {r['id'] for r in case['child'][1]['source_snapshot']['requirements']}
        identities_before = loop.context.workspace._publication_source_identities()
        revision_before = loop.context.analysis_state.requirement_revision
        requirements_before = deepcopy(loop.context.analysis_state.answer_requirements)
        history_before = load_canonical_history(loop.session_id).sha256
        confirmations_before = _owner_data_agent_agent_publication_snapshots.current_confirmation_refs(loop)
        receipt_bytes = {r['detail_ref']['path']: (cfg.sessions_resolved / loop.session_id / r['detail_ref']['path']).read_bytes()
                         for r in loop.context.analysis_state.tool_receipts}
        raw = source.read_bytes()
        accepted_before = deepcopy(loop.context.analysis_state.accepted_answers)
        marker = len(observations.events)
        try:
            source.write_bytes(raw + b'\n')
            assert loop.context.workspace._publication_source_identities() == identities_before
            assert loop.context.analysis_state.requirement_revision == revision_before
            assert loop.context.analysis_state.answer_requirements == requirements_before
            assert load_canonical_history(loop.session_id).sha256 == history_before
            assert _owner_data_agent_agent_publication_snapshots.current_confirmation_refs(loop) == confirmations_before
            assert all((cfg.sessions_resolved / loop.session_id / p).read_bytes() == b for p, b in receipt_bytes.items())
            assert _owner_data_agent_agent_publication_source_archives.revalidate_filter_source_scope(native_mean) is None, 'Child-only primitive grants no parent scope.'
            before_commit = len(observations.events)
            notice = runtime.commit(loop, {'role': 'assistant'}, answer['body'])
            committed_events = observations.events[before_commit:]
            observations.save('parent-use-raw-refusal', notice=notice, events=committed_events,
                              identities=identities_before, unchanged_requirements=requirements_before)
            assert notice is not None and loop.context.analysis_state.accepted_answers == accepted_before
            identity_calls = [e for e in committed_events if e['stage'] == '_snapshot_current_identities-return']
            assert identity_calls and any(e['result'].get('original') == identities_before['original'] for e in identity_calls)
            use_identity_calls = [e for e in committed_events if e['stage'] == '_claim_current_identities-return'
                                  and any(isinstance(arg, dict) and arg.get('id') == native_mean['id']
                                          and arg.get('target', {}).get('dataset') == 'original'
                                          and arg.get('target', {}).get('business_product', {}).get('parameters') == WINDOW
                                          for arg in e['inputs'])]
            assert use_identity_calls and all(e['result'].get('original') == identities_before['original'] for e in use_identity_calls), (
                'The true retained parent use must enter the identity owner; aggregate parent from an effect is insufficient.')
            historical_calls = [e for e in committed_events if e['stage'] == '_filter_historical_producer_receipts-return']
            producer_id = native_mean['target']['source_scope']['producer_receipt_id']
            assert historical_calls and all(producer_id not in e['result'] for e in historical_calls)
            full_fence = [e for e in committed_events if e['stage'] == 'revalidate_filter_source_scope-error'
                          and e['code'] == 'filter_scope_current'
                          and any(isinstance(arg, dict) and arg.get('id') == native_mean['id']
                                  and arg.get('target', {}).get('dataset') == 'original' for arg in e['inputs'])]
            assert full_fence, 'A different early refusal cannot sign the independently required parent fullproof.'
        finally:
            source.write_bytes(raw)
            observations.save('parent-use-case-final', events=observations.events[marker:])
    except Exception as error:
        failures.append({'case': 'parent_csv_after_candidate_before_commit', 'error_type': type(error).__name__, 'error': str(error)})
        observations.save('case-failed-parent_csv_after_candidate_before_commit', target='NOT_QUALIFIED', error_type=type(error).__name__, error=str(error))
    else:
        observations.save('case-passed-parent_csv_after_candidate_before_commit', qualified=True)
    observations.save('six-case-results', failures=failures, proposed_cases=6)
    assert not failures, failures


def _assert_selected_metadata_cleanup(events, *, require_proof=True):
    for event in events:
        if event['stage']=='source_context-return' and event['kwargs'].get('rewrite'):
            selection=event['kwargs'].get('metadata_selection')
            assert selection is not None, 'C14-selected authoring material retains its exact metadata source.'
            assert selection['answer_ref']==event['kwargs']['rewrite']['answer_ref']
        if (event['stage']=='_baseline_product_views-return' and event['kwargs'].get('members')
                and event['kwargs'].get('canonical_products') is None):
            assert event['kwargs'].get('metadata_selection') is not None
    entries = [e for e in events if e['stage'] == 'selector-enter']
    exits = [e for e in events if e['stage'] == 'selector-exit']
    assert entries and len(entries) == len(exits), 'The real selector must enter and exit; an earlier refusal is NOT_REACHED.'
    assert all(e['selection'] is not None and e['other_context_selection'] is None for e in entries)
    assert all(e['selection'] == e['previous'] for e in exits)
    begins = [e for e in events if e['stage'] == 'proof-begin' and e['selection'] is not None]
    closes = [e for e in events if e['stage'] == 'proof-close' and e['selection'] is not None]
    assert {e['proof_id'] for e in begins} <= {e['proof_id'] for e in closes}
    assert all(e['closed'] and e['cache_entries'] == e['groups'] == 0 and not e['anchor_present'] for e in closes)
    if require_proof:
        assert begins and closes, 'A successful native reconstruction must actually collect and close its read proof.'
        assert any(e['stage'] == 'proof-finish' and e['selection'] is not None and e['result'] is True for e in events)
        projections=[e['kwargs'].get('metadata_selection') for e in events
            if e['stage']=='project_deliveries-return' and e['kwargs'].get('metadata_selection') is not None]
        assert projections, 'The actual member projection must receive the selected source explicitly.'
        identity=lambda s:{k:s[k] for k in ('session_id','request_id','answer_ref','root_ids','data_identities')}
        allowed=[identity(e['selection']) for e in begins]
        assert all(identity(scope) in allowed for scope in projections)
        assert {e['consumer'] for e in events if e['stage']=='scope-mismatch-refused'}=={'hydrate','member'}
    pending={}
    for event in events:
        if event['stage']=='proof-begin':pending[event['proof_id']]=event['selection']
        elif event['stage'] in {'proof-finish','proof-close'}:
            assert event['selection']==pending[event['proof_id']]
            if event['stage']=='proof-close':pending.pop(event['proof_id'])
    assert not pending


def test_existing_literal_filter_method_window_is_not_replaced_by_observed_endpoints(engine):
    from tests.support.publication_runtime import native_tool_receipt
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.publication.presentation_scope import product_detail_paths
    from data_agent.agent.publication.renderer import Renderer
    frame=pd.DataFrame({'day':pd.to_datetime(['2026-09-01','2026-09-08','2026-09-10','2026-10-01']),
        'amount':[10,40,60,100]})
    _storage_filter(engine,frame)
    rid,result=native_tool_receipt(engine[0],'registry','describe_dataset',{'name':'actual_child','record_count':True,'sum_columns':['amount']})
    assert rid and result['shape']['rows']==2
    claims=resolve_native_products(session_id=engine[0].session_id,receipt_id=rid)[0]
    mean,=[row for row in claims
        if row['target'].get('statistic')=='mean' and row['target'].get('metric')=='amount']
    assert mean['value']==50 and mean['target']['source_scope']['parameters']==WINDOW
    rows,=[row for row in claims if row['basis_refs'][0]['result_path']==['shape','rows']]
    total,=[row for row in claims if row['target'].get('statistic')=='sum' and row['target'].get('metric')=='amount']
    assert rows['value']==2 and total['value']==100
    paths=product_detail_paths(None,[mean],[])
    render=Renderer(product_detail_paths=paths);render.bind_products([mean])
    render.add_claim(mean,context=[mean],part_id='actual_filter_window',ref=mean['id'])
    assert all(value in render.body for value in ('原筛选方法闭区间','2026-09-07','2026-09-12','2026-09-08','2026-09-10'))
    actual=render.displayed_detail_paths(mean)
    window=[['target','source_scope','parameters','start_date'],['target','source_scope','parameters','end_date'],
        ['target','source_scope','parameters','filters','date_column']]
    assert all(path in actual for path in window)
    # Only display qualification changes; the original value/window/observed
    # dates stay intact. This component is not a replacement permission oracle.
    limited={mean['id']:[path for path in paths[mean['id']] if path not in window]}
    withheld=Renderer(product_detail_paths=limited);withheld.bind_products([mean])
    withheld.add_claim(mean,context=[mean],part_id='withheld_method_window',ref=mean['id'])
    assert '窗口详情未获本轮披露资格' in withheld.body
    assert '2026-09-07' not in withheld.body and '2026-09-12' not in withheld.body
    assert '2026-09-08' in withheld.body and '2026-09-10' in withheld.body
    assert not any(path in withheld.displayed_detail_paths(mean) for path in window)
    assert mean['value']==50 and mean['target']['source_scope']['parameters']==WINDOW
    pair=[rows,total]
    qualified=product_detail_paths(None,pair,[])
    grouped=Renderer(product_detail_paths=qualified);grouped.bind_products(pair)
    for index,claim in enumerate(pair):
        grouped.add_claim(claim,context=pair,part_id='actual_pair_'+str(index),ref=claim['id'])
    assert all(value in grouped.body for value in ('2026-09-07','2026-09-12','2026-09-08','2026-09-10'))
    traces=[row for row in grouped.trace if row['kind']=='claim']
    assert len(traces)==2 and traces[0]['start']==traces[1]['start'] and traces[0]['end']==traces[1]['end']
    for claim in pair:assert all(path in grouped.displayed_detail_paths(claim) for path in window)
    restricted={ref:[path for path in allowed if path not in window] for ref,allowed in qualified.items()}
    hidden=Renderer(product_detail_paths=restricted);hidden.bind_products(pair)
    for index,claim in enumerate(pair):
        hidden.add_claim(claim,context=pair,part_id='hidden_pair_'+str(index),ref=claim['id'])
    assert '2026-09-07' not in hidden.body and '2026-09-12' not in hidden.body
    for claim in pair:assert not any(path in hidden.displayed_detail_paths(claim) for path in window)
