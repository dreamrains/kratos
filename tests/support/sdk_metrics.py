"""Opt-in measurement of the actual outbound SDK frame.

Set ``DATA_AGENT_SDK_METRICS`` to a file path to record one JSON line per
physical request. Nothing is recorded when the variable is unset, so the
normal offline suite keeps its exact behaviour and cost.
"""
from __future__ import annotations

import json
import os
import itertools
import threading
import hashlib
from copy import deepcopy

_sequence = itertools.count(1)
_lock = threading.Lock()


from contextlib import contextmanager


@contextmanager
def _profile_native_threads(label, destination):
    """One standard profiler; verify thread coverage on the observed runtime."""
    import cProfile
    import sys
    import time
    from pathlib import Path
    assert sys.getprofile() is None and threading.getprofile() is None
    profile=cProfile.Profile()
    started=time.monotonic()
    profile.enable()
    try:
        yield
    finally:
        profile.disable()
        folder=Path(destination);folder.mkdir(parents=True,exist_ok=True)
        filename=label+'.pstats'
        profile.dump_stats(str(folder/filename))
        with (folder/(label+'-coverage.json')).open('x',encoding='utf8') as out:
            json.dump({'label':label,'runtime':sys.version,'file':filename,
                'observation':'single standard cProfile; thread coverage requires the independent runtime marker witness kept with run originals; cumulative times may overlap across threads and are not total-time percentages',
                'profiled_wall_seconds':time.monotonic()-started},out,indent=2)


@contextmanager
def measured_native_calls(label):
    """Opt-in code-entry counts across existing and future Python threads.

    This observes the unchanged guards and producers, without replacing their
    callables or reading their arguments. Profiled wall time is not throughput.
    """
    destination=os.environ.get('DATA_AGENT_NATIVE_CALL_COST')
    profile_destination=os.environ.get('DATA_AGENT_NATIVE_CPROFILE')
    if profile_destination:
        assert not destination,'Entry counts and cProfile use separate observations.'
        with _profile_native_threads(label,profile_destination):
            yield
        return
    if not destination:
        yield
        return
    import sys
    import time
    from pathlib import Path
    from data_agent.agent.publication import turns
    from data_agent.llm.client import LLMClient,_convert_tools,_tool_payload
    from inspect import unwrap
    from data_agent.agent.execution_authorization import require_tool_permission
    from data_agent.tools.registry import ToolDefinition,ToolRegistry
    from data_agent.tools import data_understand,eda,data_transform,forecasting,multifile,curve_fitting,factor_analysis,file_ops,statistics
    from data_agent.session.workspace import Workspace
    from data_agent.agent.analysis_state import AnalysisSessionState
    from data_agent.agent.publication import products,native,renderer,answer_source,answer_references,accepted_answers,contracts,runtime,snapshots
    from data_agent.agent.publication.service import PublicationService
    from data_agent.tools import result_reference
    from data_agent.agent.execution_authorization import read_authorization_record,read_authorization_original
    from data_agent.agent.operation_effects import capture_execution_binding,seal_execution_binding
    from data_agent.session.history import load_canonical_history,commit_accepted_answer
    from copy import deepcopy as copy_original
    functions={
        'frame.validate':turns.RequestFrame.validate,
        'frame.validate_admission':turns.RequestFrame.validate_admission,
        'frame.require_offered_tool':turns.RequestFrame.require_offered_tool,
        'native.admit':turns.admit_native_call,
        'sdk.tool_payload':_tool_payload,
        'sdk.validate_tools':_convert_tools,
        'sdk.physical_request_admission':LLMClient._admit_request,
        'permission.require':require_tool_permission,
        'registry.require_current_call':ToolRegistry._require_current_call,
        'schema.argument_errors':ToolDefinition.argument_errors,
        'producer.describe':unwrap(data_understand.describe_dataset),
        'producer.quick_profile':data_understand._quick_profile_result,
        'producer.readiness':data_understand._readiness_result,
        'producer.preview':data_understand._preview_result,
        'producer.quality':data_understand._quality_result,
        'producer.interpret':data_understand._interpret_result,
        'producer.period_comparison':eda._period_comparison_result,
        'producer.group_aggregate':data_transform._group_aggregate_result,
        'producer.time_series':eda._time_series_result,
        'producer.segmentation':eda._segmentation_result,
        'producer.cohort':eda._cohort_result,
        'producer.funnel':eda._funnel_result,
        'producer.ranking':eda._top_n_selection,
        'producer.attribution':factor_analysis._factor_result,
        'producer.forecast':forecasting._forecast_result,
        'producer.forecast_input':forecasting._forecast_input,
        'producer.synthesis':multifile._time_synthesis_result,
        'producer.curve_fit':curve_fitting._fit,
        'producer.ab_test':statistics._ab_test_result,
        'metadata.curve':curve_fitting._curve_method,
        'metadata.forecast':forecasting._forecast_method,
        'metadata.synthesis':multifile._synthesis_method_details,
        'metadata.contribution':eda._contribution_method,
        'metadata.funnel':eda._funnel_method,
        'metadata.transform':data_transform._transform_method,
        'method.members':native.method_members,
        'method.forecast_items':forecasting.forecast_method_items,
        'method.curve_items':curve_fitting.curve_method_items,
        'method.curve_point_items':curve_fitting.curve_point_method_items,
        'method.synthesis_items':multifile.synthesis_method_items,
        'method.synthesis_contribution_items':multifile.synthesis_contribution_items,
        'method.time_series_items':eda.time_series_method_items,
        'method.attribution_items':factor_analysis.attribution_method_items,
        'method.ranking_items':eda.top_n_method_items,
        'method.segmentation_items':eda.segmentation_method_items,
        'method.cohort_items':eda.cohort_method_items,
        'method.funnel_items':eda.funnel_method_items,
        'method.contribution_items':eda.contribution_method_items,
        'method.ab_items':statistics.ab_method_items,
        'method.transform_items':data_transform.transform_method_items,
        'input.commit':Workspace.commit_ingestion,
        'input.namespace_beforeimage':Workspace._namespace_transaction.__wrapped__,
        'terminal.beforeimage':turns.terminal_state_transaction.__wrapped__,
        'terminal.prepare':turns.prepare_terminal_draft,
        'publication.snapshot':snapshots.snapshot_for_turn,
        'publication.service':PublicationService.__init__,
        'publication.publish':runtime.publish,
        'publication.compose':PublicationService.publish,
        'publication.once_review':PublicationService._evaluate_review,
        'publication.commit':runtime.commit,
        'answer.save':unwrap(commit_accepted_answer),
        'state.serialize':AnalysisSessionState.to_dict,
        'file.page_owner':file_ops._read_file_page,
        'history.read':unwrap(load_canonical_history),
        'authorization.read_record':read_authorization_record,
        'authorization.read_original':read_authorization_original,
        'dispatch.capture':capture_execution_binding,
        'dispatch.seal':seal_execution_binding,
        'products.implementation_hash':products._implementation,
        'products.collect':products.collect_products,
        'products.read':products.read_products,
        'products.adapt_native':native._native_products,
        'result.digest':result_reference.structured_result_digest,
        'result.verify_identity':result_reference.verify_result_identity,
        'presentation.collect':renderer.presentation_slots,
        'answer.render_span':renderer.rendered_text,
        'hash.digest':renderer.digest,
        'presentation.escape':renderer.escape,
        'references.catalog':answer_references.build_reference_catalog,
        'references.compile':answer_references.compile_runs,
        'answer.public_view':answer_source.build_view,
        'answer.read_original':accepted_answers.read_answer,
        'answer.decode_original':accepted_answers._parse_accepted_answer,
        'answer.source_page':answer_source.source_page,
        'answer.encoded_view':answer_source._encoded_view,
        'file.result':file_ops._file_result,
        'file.capture':file_ops._capture_file_binding,
        'file.verify':file_ops._verify_file_binding,
        'text.encode':contracts.encode,
        'deepcopy.all_entries':copy_original,
        'io.read_bytes':Path.read_bytes,
        'io.read_text':Path.read_text,
    }
    codes={function.__code__:name for name,function in functions.items()}
    counts={name:{} for name in functions}
    counts['answer.span_digests']={}
    counts['answer.view_serializations']={}
    counts['answer.view_digests']={}
    counts['deepcopy.owner_entries']={}
    prior_main,prior_threads=sys.getprofile(),threading.getprofile()
    assert prior_main is None and prior_threads is None,'Cost observation requires an unprofiled process.'
    def observed(frame,event,arg):
        if event=='call' and (name:=codes.get(frame.f_code)) is not None:
            thread=threading.current_thread().name
            with _lock:counts[name][thread]=counts[name].get(thread,0)+1
            if name=='hash.digest' and frame.f_back is not None and frame.f_back.f_code is renderer.rendered_text.__code__:
                with _lock:
                    entries=counts['answer.span_digests'];entries[thread]=entries.get(thread,0)+1
            if name in {'text.encode','hash.digest'} and frame.f_back is not None and frame.f_back.f_code is answer_source._encoded_view.__code__:
                label='answer.view_serializations' if name=='text.encode' else 'answer.view_digests'
                with _lock:
                    entries=counts[label];entries[thread]=entries.get(thread,0)+1
            if name=='deepcopy.all_entries' and frame.f_back is not None and frame.f_back.f_globals.get('__name__')!='copy':
                with _lock:
                    entries=counts['deepcopy.owner_entries'];entries[thread]=entries.get(thread,0)+1
    started=time.monotonic()
    cpu_started=time.process_time()
    threading.setprofile_all_threads(observed)
    try:
        yield
    finally:
        threading.setprofile_all_threads(prior_threads)
        sys.setprofile(prior_main)
        folder=Path(destination);folder.mkdir(parents=True,exist_ok=True)
        with (folder/(label+'.json')).open('x',encoding='utf8') as out:
            json.dump({'observation':'code entries; all existing and future Python threads',
                'deepcopy_observation':'all_entries includes recursive copy internals; owner_entries counts callers outside copy, not distinct full-state snapshots',
                'label':label,'profiled_wall_seconds':time.monotonic()-started,
                'profiled_cpu_seconds':time.process_time()-cpu_started,
                'counts_by_thread':counts,'totals':{name:sum(rows.values()) for name,rows in counts.items()}},out,indent=2)


def _token_count(text):
    """Local estimate only; None when no tokenizer is available."""
    try:
        import tiktoken
        return len(tiktoken.get_encoding(os.environ.get('MODEL_TOKENIZER', 'o200k_base')
                                         .split(':', 1)[-1]).encode(text))
    except Exception:  # noqa: BLE001 - measurement must never fail a test
        return None


def record(kwargs, *, purpose=None, identity=None):
    path = os.environ.get('DATA_AGENT_SDK_METRICS')
    if not path:
        return
    messages = list(kwargs.get('messages') or [])
    system = kwargs.get('system')
    if system is None and messages and messages[0].get('role') == 'system':
        system = messages[0].get('content')
        messages = messages[1:]
    system = system if isinstance(system, str) else json.dumps(system or '', ensure_ascii=False, default=str)
    visible = messages
    tools = kwargs.get('tools') or []
    body = {key: value for key, value in kwargs.items() if key not in {'api_key', 'api_base'}}
    request_text = json.dumps(body, ensure_ascii=False, default=str)
    row = {
        'purpose': purpose,
        'identity': identity or {},
        'measurement_boundary': 'sdk_transport_dispatch',
        'tool_count': len(tools),
        'tool_schema_bytes': len(json.dumps(tools, ensure_ascii=False, default=str).encode()),
        'tool_names': [((tool.get('function') or tool).get('name')) for tool in tools],
        'system_bytes': len(system.encode()),
        'history_messages': len(visible),
        'history_bytes': len(json.dumps(visible, ensure_ascii=False, default=str).encode()),
        'request_bytes': len(request_text.encode()),
        'request_tokens_estimate': _token_count(request_text),
        'system_tokens_estimate': _token_count(system),
    }
    if purpose == 'main' and '<tool_catalogue>\n' in system:
        from data_agent.tools.registry import registry
        from data_agent.agent.loop import catalogue_text
        current = catalogue_text(registry)
        legacy = json.dumps(registry.catalogue(), ensure_ascii=False)
        marker = '<tool_catalogue>\n' + current
        assert system.count(marker) == 1, 'Catalogue sample does not match this actual request'
        paired = deepcopy(body)
        if 'system' in paired:
            paired['system'] = paired['system'].replace(marker, '<tool_catalogue>\n' + legacy, 1)
        else:
            paired['messages'][0]['content'] = system.replace(marker, '<tool_catalogue>\n' + legacy, 1)
        old_text = json.dumps(paired, ensure_ascii=False, default=str)
        row['paired_catalogue'] = {
            'basis': 'same dispatched frame; reconstruct only prior JSON catalogue formatting',
            'current_bytes': len(request_text.encode()), 'prior_format_bytes': len(old_text.encode()),
            'current_tokens_estimate': row['request_tokens_estimate'],
            'prior_format_tokens_estimate': _token_count(old_text),
            'identical_tools_sha256': hashlib.sha256(json.dumps(tools, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
        }
    if os.environ.get('DATA_AGENT_SDK_METRICS_TEXT'):
        # Opt-in second switch: keep the exact text for section analysis.
        row['system_text'] = system
        row['tools_text'] = json.dumps(tools, ensure_ascii=False, default=str)
        row['actual_request'] = json.loads(request_text)
    with _lock:
        row['physical_sequence'] = next(_sequence)
        with open(path, 'a', encoding='utf-8') as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + '\n')
