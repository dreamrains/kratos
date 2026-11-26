from __future__ import annotations
from data_agent.llm.client import ToolCall

from pathlib import Path

import pandas as pd
import pytest
from tests.support.publication_inputs import load_original_input
from tests.support.publication_runtime import native_operation_request,native_method_call,native_tool_receipt
from tests.support.execution_authorization import authorize_existing_request

from tests.test_trusted_publication_semantics import engine
from data_agent.tools.registry import registry


@pytest.mark.parametrize('count', [2, 16])
def test_joint_alignment_keeps_every_real_parent_unknown_and_cold_product_without_raw_grant(engine, count):
    from copy import deepcopy
    from contextvars import Context
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.facts import load_execution_binding, load_receipt_result
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.web.agent_manager import AgentManager
    from tests.support.publication_inputs import persist_original_data, read_original_frame
    loop, cfg = engine
    names = [f'source_{index}' for index in range(1, count + 1)]
    for index, name in enumerate(names, 1):
        persist_original_data(loop, name, pd.DataFrame({
            'day': pd.to_datetime(['2026-09-01', '2026-09-02']),
            'value': [index, None if index == 1 else 2 * index]}))
    parents = {name: loop.context.workspace._publication_data_identity(name) for name in names}
    native_operation_request(loop, '按day对齐明确的各source原值，保全部父源、未知值和真实零；保存aligned。',
                             ['synthesize_time_series'])
    receipt_id, output = native_tool_receipt(loop, 'registry', 'synthesize_time_series', {
        'datasets': ','.join(names), 'date_col': 'day',
        'metrics': ','.join(name + ':value' for name in names), 'save_as': 'aligned'}, result_kind='tool')
    assert receipt_id, output
    result = output.data
    assert result['aligned_rows'] == 2 and result['status'] == 'partial'
    assert set(result['source_identities']) == set(names)
    assert result['source_identities'] == parents
    expected = [{name: index for index, name in enumerate(names, 1)},
                {name: None if index == 1 else 2 * index for index, name in enumerate(names, 1)}]
    assert [{name: row[name] for name in names} for row in result['aligned_data']] == expected
    assert result['missing_aligned_dates'] == {name: int(name == names[0]) for name in names}
    actual = read_original_frame(loop, 'aligned')
    assert list(actual.columns) == ['date', *names] and len(actual) == 2
    assert pd.isna(actual.loc[1, names[0]])
    receipt = next(row for row in loop.context.analysis_state.tool_receipts if row['id'] == receipt_id)
    binding = load_execution_binding(loop.context, receipt)
    assert binding['input_data_identities'] == parents
    assert set(result['derived_identity']['parent_version_ids']) == {row['version_id'] for row in parents.values()}
    path = cfg.sessions_resolved / loop.session_id / receipt['detail_ref']['path']
    raw = path.read_bytes()
    def cold_read():
        manager = AgentManager(client_factory=lambda **_: object(), auxiliary_client_factory=lambda: object())
        cold = manager.get_or_create(loop.session_id)
        with use_agent_context(cold.context):
            assert cold.context.workspace.get(names[0]) is None
            original = load_receipt_result(session_id=cold.session_id, receipt_id=receipt_id)[2]
            claims = resolve_native_products(session_id=cold.session_id, receipt_id=receipt_id)[0]
            assert original == result
            aligned = next(row for row in claims if row['basis_refs'][0]['result_path'] == ['aligned_data'])
            assert aligned['value'] == result['aligned_data']
            assert set(aligned['basis_refs'][0]['data_identities']) == {*names, 'aligned'}
            assert cold.context.workspace.get(names[0]) is None
            return deepcopy(cold.context.analysis_state.tool_receipts)
    assert Context().run(cold_read) == loop.context.analysis_state.tool_receipts
    assert path.read_bytes() == raw


def _load(loop,name,filename):
    from tests.support.real_data_manifest import reference_data_path
    source=reference_data_path(filename)
    if not source.is_file():pytest.skip('缺必要原件：'+source.name+'；不计通过')
    receipt,result=load_original_input(loop,source,name)
    assert receipt and result['status']=='loaded'


def test_r04_aligns_three_real_game_files_with_explicit_coverage_and_lineage(engine):
    loop,_=engine
    _load(loop,"r04_rewarded", "游戏A激励视频汇总数据报表.xlsx")
    _load(loop,"r04_iap", "游戏A内购数据.xlsx")
    _load(loop,"r04_banner", "游戏Abanner汇总数据.xlsx")
    native_operation_request(loop,'按共同原日期对齐r04_rewarded视频广告收入、r04_iap内购收入与r04_banner的BN_广告收入，保覆盖、未知值及三父源，保存r04_aligned_daily。',['synthesize_time_series'])
    result = native_method_call(loop,'synthesize_time_series',
        "r04_rewarded,r04_iap,r04_banner",
        metrics="r04_rewarded:视频广告收入,r04_iap:内购收入,r04_banner:BN_广告收入",
        save_as="r04_aligned_daily",
    )
    assert result.data["status"] == "supported"
    assert result.data["aligned_rows"] == 248
    assert all(item["distinct_dates"] == 248 for item in result.data["coverage"].values())
    identity = result.data["derived_identity"]
    assert len(identity["parent_version_ids"]) == 3
    assert all(value == 0 for value in result.data["missing_aligned_dates"].values())




def test_multifile_requires_every_explicit_metric_and_dataset(engine):
    loop,_=engine
    _load(loop,"r04_only_banner", "游戏Abanner汇总数据.xlsx")
    native_operation_request(loop,'对齐r04_only_banner与missing，每个来源必须先有明确指标；不读取缺少指标的对象或制造新表。',['synthesize_time_series'])
    authorize_existing_request(loop,proposed=[ToolCall('original_missing_metric','synthesize_time_series',{'datasets':'r04_only_banner,missing','metrics':'r04_only_banner:BN_广告收入'})],permitted=['synthesize_time_series'])
    rid,result=native_tool_receipt(loop,'automatic','synthesize_time_series',{'datasets':'r04_only_banner,missing','metrics':'r04_only_banner:BN_广告收入'})
    assert not rid and result['error_type']=='invalid_parameter' and '每个数据集必须指定一个 metric' in result['error']
    assert not any(r['tool_name']=='synthesize_time_series' for r in loop.context.analysis_state.tool_receipts)


def test_multifile_synthesis_is_registered_for_provider_neutral_routing():
    registry._ensure_discovered()
    assert registry.get("synthesize_time_series") is not None
    assert registry.capability_for("synthesize_time_series")["capability_id"] == "analysis.multi_file_time_synthesis"


def test_original_r05_explicit_merge_uses_actual_pairs_and_persists_same_answer(engine,tmp_path):
    from collections import Counter
    import hashlib,io,json
    from tests.support.real_data_manifest import reference_data_path
    from tests.test_shared_contract_normal_chains import _Main,_app,_events
    from tests.test_n2_request_delivery import RemainingReview
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.web.agent_manager import AgentManager
    paths=[reference_data_path(n) for n in ['省钱卡订单.xlsx','省钱卡0201到0510购卡用户付费数据.xlsx']]
    expected_sha=['9475ab522503a735a49cd82346d655d9a38040e951a52c08b6b621f98323d4d3','cb0dab0ad6e0f8b7edf3ba2476bc525371f667a934242d29cf8d891a60e8ab03']
    missing=[p.name for p in paths if not p.is_file()]
    if missing:pytest.skip('缺必要原件：'+', '.join(missing)+'；不计通过')
    originals=[p.read_bytes() for p in paths]
    assert [hashlib.sha256(b).hexdigest() for b in originals]==expected_sha
    frames=[pd.read_excel(io.BytesIO(b)) for b in originals]
    counts=[Counter(f['user_id'].dropna()) for f in frames]
    assert [len(f) for f in frames]==[71,13757]
    assert [len(c) for c in counts]==[63,62] and len(counts[0].keys() & counts[1].keys())==62
    assert all(f['user_id'].notna().all() for f in frames)
    assert sum(v*counts[1][k] for k,v in counts[0].items())==15315
    main=_Main([],[{'kind':'claim','tool':'describe_dataset','dataset':'joined','statistic':'rows'}]);review=RemainingReview(originals=['加载card_orders、user_flow两份附件。明确按user_id做inner合并，保留重复键的全部配对，保存为joined；只报告joined记录数，不将同键关系解释为因果。']);review.authorization_permissions='all'
    origin,cfg=engine;origin._reset_turn_tracking()
    app,manager=_app(main,review);sid='r05_actual_merge'
    with app.test_client() as http:
        tickets=[http.post('/api/upload',data={'file':(io.BytesIO(b),p.name)},content_type='multipart/form-data').get_json() for p,b in zip(paths,originals)]
        main.actions=[*[('load_data',{'source':'upload:'+t['upload_id'],'name':name}) for t,name in zip(tickets,['card_orders','user_flow'])],
            ('start_analysis',{'datasets':['card_orders','user_flow']}),
            ('transform_data',{'name':'card_orders','operation':'merge','other_name':'user_flow','merge_on':'user_id','merge_how':'inner','save_as':'joined'}),
            ('describe_dataset',{'name':'joined','record_count':True,'sum_columns':[]})]
        events=_events(http.post('/api/chat',json={'session_id':sid,'uploads':tickets,'message':'加载card_orders、user_flow两份附件。明确按user_id做inner合并，保留重复键的全部配对，保存为joined；只报告joined记录数，不将同键关系解释为因果。'}))
        end,=[v for k,v in events if k=='turn_end'];assert end['status']=='completed',events
        ref=manager.get(sid).context.analysis_state.accepted_answers[-1]
        answer=read_answer(sid,ref)
        assert '15315' in answer['body']
        assert any(c['target'].get('dataset')=='joined' and c['target'].get('statistic')=='rows' and c['value']==15315 for c in answer['source_snapshot']['claims'])
        from data_agent.agent.context import use_agent_context
        loop=manager.get(sid)
        with use_agent_context(loop.context):identity=loop.context.workspace._publication_data_identity('joined')
        assert len(identity['parent_version_ids'])==2
        assert len(review.authorization_requests)==1
        app.config['agent_manager']=AgentManager(client_factory=lambda **_: (_ for _ in ()).throw(AssertionError('Cold GET must not call a model')))
        cold=http.get('/api/sessions/'+sid).get_json()
        saved=next(m for m in cold['messages'] if m.get('answer_ref')==ref)
        assert saved['content']==answer['body'] and read_answer(sid,ref)==answer
        exported=http.post('/api/sessions/'+sid+'/export-reply',json={'reply_id':saved['reply_id'],'format':'markdown'}).get_json()
        assert exported.get('artifact_path'),exported
        assert answer['body'].replace('\r\n','\n') in http.get('/api/files/'+exported['artifact_path']).get_data(as_text=True).replace('\r\n','\n')
    assert [p.read_bytes() for p in paths]==originals
    (tmp_path/'r05-current.json').write_text(json.dumps({'input_sha256':expected_sha,'independent_rows':15315,'identity':identity,'answer':answer,'events':events,'Provider':0},ensure_ascii=False,indent=2),encoding='utf-8')
