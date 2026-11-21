from __future__ import annotations

from pathlib import Path

import pandas as pd

from tests.test_trusted_publication_semantics import engine
from data_agent.session.workspace import workspace
from data_agent.tools.multifile import synthesize_time_series
from data_agent.tools.registry import registry


ROOT = Path("reference/test_doc")


def _load(name: str, filename: str) -> None:
    workspace.remove(name)
    workspace.add(name, pd.read_excel(ROOT / filename, sheet_name="数据"))


def test_r04_aligns_three_real_game_files_with_explicit_coverage_and_lineage():
    _load("r04_rewarded", "游戏A激励视频汇总数据报表.xlsx")
    _load("r04_iap", "游戏A内购数据.xlsx")
    _load("r04_banner", "游戏Abanner汇总数据.xlsx")
    result = synthesize_time_series(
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




def test_multifile_requires_every_explicit_metric_and_dataset():
    _load("r04_only_banner", "游戏Abanner汇总数据.xlsx")
    result = synthesize_time_series("r04_only_banner,missing", metrics="r04_only_banner:BN_广告收入")
    assert "每个数据集必须指定一个 metric" in result.summary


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
    originals=[p.read_bytes() for p in paths]
    assert [hashlib.sha256(b).hexdigest() for b in originals]==expected_sha
    frames=[pd.read_excel(io.BytesIO(b)) for b in originals]
    counts=[Counter(f['user_id'].dropna()) for f in frames]
    assert [len(f) for f in frames]==[71,13757]
    assert [len(c) for c in counts]==[63,62] and len(counts[0].keys() & counts[1].keys())==62
    assert all(f['user_id'].notna().all() for f in frames)
    assert sum(v*counts[1][k] for k,v in counts[0].items())==15315
    main=_Main([],[{'kind':'claim','tool':'describe_dataset','dataset':'joined','statistic':'rows'}]);review=RemainingReview(originals=['加载card_orders、user_flow两份附件。明确按user_id做inner合并，保留重复键的全部配对，保存为joined；只报告joined记录数，不将同键关系解释为因果。']);review.authorization_permissions='all'
    app,manager=_app(main,review);sid='r05_actual_merge';_,cfg=engine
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
