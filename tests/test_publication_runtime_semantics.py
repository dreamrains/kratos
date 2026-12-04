from tests.support.source_units import external_source_write
from tests.support.publication_inputs import persist_original_data
from tests.support.component_drafts import model_product_slots
from tests.support.publication_runtime import declare_review_original
from data_agent.agent.confirmation import runtime as confirmation_runtime
import json as _component_json
from tests.support.component_drafts import component_candidate, component_snapshot, persist_component_answer
from tests.support.rewrite_author import rewrite_response
from tests.support.review_observation import observed_turn, observed_events, observe_review
from tests.support.publication_runtime import is_publication_review
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from tests.support.rendered_text import has_numeric_literal
from tests.test_trusted_publication_semantics import engine
from tests.test_shared_contract_normal_chains import engine as http_engine
"""Publication contract tests: semantics. Shared fixtures have one owner."""
from copy import deepcopy
from data_agent.agent.publication.contracts import encode
from tests.test_trusted_publication_semantics import execute
from types import SimpleNamespace
import json
import pytest
from tests.support.publication_runtime import AppClient, draft, request, _NativeProductModel


_DESCRIBE_PERMIT=('tool_search','start_analysis','describe_dataset')


class _AccountingModel(_NativeProductModel):
    """Frozen net oracle, independent of the model's chosen display products."""
    def __init__(self, dataset, net, costs, actions, mapping_source=None):
        self.net, self.costs, self.mapping_source = net, costs, mapping_source
        super().__init__('', dataset, None, None, [], actions,
            product_filters=[{'kind':'claim','tool':'transform_data','dataset':dataset,'statistic':'accounting_net'}],
            expected_root_kind='result', terminal_content=[{'purpose':'limitation',
                'text':'仅按当前已确认原列计算账面差额；单位未知，增量收入列不能证明促销因果。'}])
        self.batch_actions = True
        # A question consumes the actual source after load/start transactions.
        self.coalesce_tools = {'ask_user_question'}

    def review_live(self,view):
        response=super().review_live(view);doc=json.loads(response.text)
        if self.net is None:
            for slot,part in view['parts'].items():
                row=doc['decisions'][slot]
                row.update(disposition='gap',reason='No confirmed original net formula result is available.')
                if part['kind']=='text':row['fixed_text']=part['text']
        response.text=json.dumps(doc,ensure_ascii=False)
        return response


def _accounting_actions(dataset, source=None, reload=False, continuation=False):
    actions = []
    if source:
        actions.append(('reload_data' if reload else 'load_data', {'source':source, 'name':dataset}))
        if not reload:
            actions.append(('start_analysis', {'datasets':[dataset]}))
    if reload:
        actions.append(('replace_current_analysis_source', {'data':dataset, 'replacement':dataset}))
    elif continuation:
        actions.append(('continue_analysis', {}))
    mapping = {'exact_span':'账面净收益', 'dataset':dataset, 'column':'incremental_revenue',
        'cost_scopes':[['coupon_cost'], ['coupon_cost','channel_cost']]}
    if not continuation:
        actions.append(('ask_user_question', {'question': '请确认账面净收益的成本口径。',
                                              'options': [], 'measurement_mapping': mapping}))
    actions += [('transform_data', {'name':dataset, 'operation':'group_aggregate', 'group_by':['channel'],
            'aggregations':[{'column':column, 'functions':['sum']} for column in
                ['incremental_revenue','coupon_cost','channel_cost']]})]
    return actions


class _UploadObjectChoice:
    """Author object proposals and continuations only from actual public inputs."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.object_proposal = None
        self.object_selection = None
    def chat(self, messages, system='', tools=None, **kwargs):
        from tests.support.fixed_compaction import fixed_compaction_response
        _summary_response = fixed_compaction_response(self, messages, system=system, tools=tools, **{k: v for k, v in kwargs.items() if k not in {'system', 'tools'}})
        if _summary_response is not None:
            return _summary_response
        from tests.support.publication_runtime import public_request_original
        if '</accepted_answer_contract>\n' in system:
            view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
            source_ref, original = public_request_original(view, messages)
            if self.object_selection is None:
                start = max(index for index, message in enumerate(messages)
                            if message.get('role') == 'user' and message.get('content') == original)
                choices = []
                for message in messages[start+1:]:
                    content = message.get('content', '')
                    if (message.get('role') != 'user' or not isinstance(content, str)
                            or not content.startswith('<confirmation_response')):
                        continue
                    value = content.split('\nUser answered: ', 1)[1].rsplit('\n</confirmation_response>', 1)[0]
                    try:
                        selected = json.loads(value)
                    except ValueError:
                        continue
                    if (isinstance(selected, list) and selected
                            and all(isinstance(row, dict) and set(row) == {'upload_id', 'dataset', 'relation'}
                                    and row['relation'] == 'replace' for row in selected)):
                        choices.append(selected)
                if choices:
                    assert len(choices) == 1, 'The original request must have one genuine object-selection response.'
                    selected = choices[0]
                    if self.object_proposal is not None:
                        relations = self.object_proposal['relations']
                        assert len(selected) == len(relations)
                        assert {row['upload_id'] for row in selected} == {row['upload_id'] for row in relations}
                        assert all(row['dataset'] in next(r['candidates'] for r in relations
                            if r['upload_id'] == row['upload_id']) for row in selected)
                    for row in selected:
                        self.public_upload_filename(row['upload_id'], view, messages[start+1:])
                    self.object_selection = deepcopy(selected)
                    self.after_object_selection(view, messages[start+1:])
            if self.object_proposal is None and self.object_selection is None:
                offered = view['current_uploads']
                assert offered['uploads'] and offered['prior_objects']
                self.object_proposal = {'source_ref': source_ref, 'relations': [
                    {'upload_id': upload['upload_id'], 'relation': 'replace',
                     'candidates': list(offered['prior_objects'])} for upload in offered['uploads']]}
                self.actions = [('ask_user_question', {'upload_object_binding': encode(self.object_proposal)})]
            elif self.object_selection is None and not self.actions:
                raise AssertionError('No genuine public object-selection response reached the main model.')
        return super().chat(messages, system=system, tools=tools, **kwargs)

    @staticmethod
    def public_upload_filename(upload_id, view, messages):
        import re

        filenames = {u['filename'] for u in view.get('current_uploads', {}).get('uploads', [])
                     if u['upload_id'] == upload_id}
        # Cold recovery also exposes the original verified attachment context
        # in public messages; no private ticket or remembered host state is read.
        for message in messages:
            content = message.get('content', '')
            if (message.get('role') == 'system' and isinstance(content, str)
                    and content.startswith('<uploaded_data_context>')):
                for line in content.splitlines():
                    match = re.fullmatch(
                        r'- (.+?) \(upload_id='+re.escape(upload_id)
                        +r', source=upload:[^,]+, suggested_name=[^,]+, sha256=sha256:[0-9a-f]{64}\)', line)
                    if match:
                        filenames.add(match[1])
        assert len(filenames) == 1, 'The selected ticket must retain one actual public filename after recovery.'
        return next(iter(filenames))

    def after_object_selection(self, view, messages):
        pass


class _UploadObjectAccountingModel(_UploadObjectChoice, _AccountingModel):
    def after_object_selection(self, view, messages):
        selected, = self.object_selection
        self.dataset = selected['dataset']
        source = 'upload:'+selected['upload_id']
        self.actions = _accounting_actions(self.dataset, source=source, reload=True)


class _UploadObjectsOnlyModel(_UploadObjectChoice, _NativeProductModel):
    pass


def _assert_accounting_originals(loop,cfg,answer, dataset,net,costs,confirmation_id,response_id,sums,identity=None):
    """Observe actual originals after publication; never add proof fields to review."""
    import hashlib
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.facts import load_receipt_result
    card=confirmation_runtime.confirmation_service(loop).get(loop.session_id,confirmation_id)
    formula={'schema_version':'metric_scope_formula.v1','dataset':dataset,
        'effect_column':'incremental_revenue','cost_columns':costs}
    assert card.status.value=='resolved' and card.response_id==response_id
    assert json.loads(card.response)==formula
    source=card.resolution_params['measurement_mapping']['source_message_ref']
    with use_agent_context(loop.context):
        identity=identity or loop.context.workspace._publication_data_identity(dataset)
    assert identity['version_id']==card.data_version
    published={p['ref'] for p in answer['render_trace'] if p['kind']=='claim' and p['disposition']=='accepted'}
    claims=[c for c in answer['source_snapshot']['claims'] if c['id'] in published
        and c['target'].get('dataset')==dataset and c['target'].get('statistic')=='accounting_net'
        and c['target'].get('source_message_ref')==source]
    assert claims
    paths=[['measurement_records',0,column+'_sum'] for column in ['incremental_revenue']+costs]
    for claim in claims:
        assert float(claim['value'])==net and claim['unit'] is None
        assert claim['target']['tool']=='transform_data' and not claim['target'].get('completion_gap')
        proof=claim['derivation']
        assert proof['operator']=='confirmed_sum_difference' and proof['formula']==formula
        assert proof['confirmation_id']==card.confirmation_id and proof['response_id']==response_id
        assert proof['operand_paths']==paths and [b['result_path'] for b in claim['basis_refs']]==paths
        actual={}
        for column,basis in zip(['incremental_revenue']+costs,claim['basis_refs']):
            assert basis['tool_name']=='transform_data' and basis['session_id']==loop.session_id
            assert basis['data_identities'][dataset]==identity
            with use_agent_context(loop.context):
                _,receipt,result,binding=load_receipt_result(session_id=loop.session_id,receipt_id=basis['receipt_id'])
            assert receipt['tool_name']=='transform_data' and receipt['arguments']['name']==dataset
            assert receipt['arguments']['operation']=='group_aggregate'
            assert basis['result_sha256']==binding['result_sha256']
            assert binding['data_identities'][dataset]==identity
            own=(cfg.sessions_resolved/loop.session_id).resolve()
            path=(own/receipt['detail_ref']['path']).resolve()
            assert path.is_relative_to(own/'tool_outputs')
            raw=path.read_bytes()
            assert 'sha256:'+hashlib.sha256(raw).hexdigest()==receipt['detail_ref']['sha256']
            assert json.loads(raw)==result
            value=result
            for part in basis['result_path']:value=value[part]
            assert value==sums[column]
            actual[column]=float(value)
        assert actual['incremental_revenue']-sum(actual[column] for column in costs)==net


@pytest.mark.parametrize('marker', ['INTENT-04', 'INTENT-04-REORDER'])
def test_original_nine_card_outputs_keep_eight_measurements_one_missing_denominator_and_order(engine, tmp_path, marker):
    from scripts.testing.run_p7_browser_rehearsal import _write_fixtures, P4_REQUESTS, P4_CARD_METRICS, P4_CARD_CODE
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, cfg = engine
    cfg.workspace_resolved.joinpath('inbox').mkdir(parents=True, exist_ok=True)
    _write_fixtures(cfg.workspace_resolved.parent)
    original = f'【{marker}】' + P4_REQUESTS[marker][0]
    names = ['card_users', 'card_coupons', 'card_before', 'card_after']
    from tests.support.native_publication_cases import card_method_part
    client = _NativeProductModel(original, None, 'run_python', {'code': P4_CARD_CODE, 'inputs': names, 'outputs': [{'key': metric, 'kind': 'table' if metric in {'购买偏好', '付费频次', '金额区间分布'} else 'measurement'} for metric in P4_CARD_METRICS if metric != '付费ARPU']}, [], terminal_content=[card_method_part(P4_REQUESTS[marker][2])], expected_result_available=False)
    for name, filename in zip(names, ['F-CARD.csv', 'F-COUPON.csv', 'F-PAY-BEFORE.csv', 'F-PAY-AFTER.csv']):
        _, loaded = execute(loop, 'load_data', {'source': filename, 'name': name})
        assert not loaded.get('error')
    loop.client = loop.auxiliary_llm_client = client
    events = observed_events(loop, 'stream_turn', original)
    assert not [e for e in events if e['type'] in {'error', 'suspended'}], events
    accepted = read_answer(loop.session_id, load_session(loop.session_id)['messages'][-1]['answer_ref'])
    reqs = accepted['source_snapshot']['requirements']
    claims = {c['id']: c for c in accepted['source_snapshot']['claims']}
    outcomes = {o['requirement_id']: o for o in accepted['requirement_outcomes']}
    expected = {'最终收益': 124.0, '复购率': 2 / 3, '购买偏好': {'A': 50.0, 'B': 50.0}, '付费频次': {'u1': 2, 'u2': 1, 'u3': 2}, '人均付费金额': 100 / 3, '日均付费金额': 100 / 3, '单次付费金额': 20.0, '金额区间分布': {'[0,20)': 2, '[20,40)': 3}}
    roots = [r for r in reqs if r.get('request_root')]
    assert len(roots) == 1 and roots[0]['text'] == f'【{marker}】' + P4_REQUESTS[marker][0]
    assert outcomes[roots[0]['id']]['status'] == 'partial'
    products = {c['basis_refs'][0]['result_path'][-1]: c for c in claims.values() if c['target']['tool'] == 'run_python'}
    assert set(products) == set(expected)
    for metric, value in expected.items():
        assert products[metric]['value'] == value
        assert products[metric]['basis_refs'][0]['result_path'] == ['result_data', metric]
        assert products[metric]['target']['completion_gap']['status'] == 'evidence_insufficient'
    assert '付费ARPU' not in products and '判断连续付费是否因省钱卡刺激提升' not in products
    assert set(loop.context.workspace.list_datasets()) >= {'card_users', 'card_coupons', 'card_before', 'card_after'}
    receipts = loop.context.analysis_state.tool_receipts
    assert [r['tool_name'] for r in receipts].count('load_data') == 4
    assert [r['tool_name'] for r in receipts].count('start_analysis') == 1
    assert [r['tool_name'] for r in receipts].count('run_python') == 1
    assert not any((r['tool_name'] == 'record_analysis_plan' for r in receipts))
    expected_methods = {'最终收益': 'card_after.amount合计+card_users.card_amount合计-card_coupons.coupon_cost合计', '复购率': '至少两笔支付的user_id数/card_users中不同user_id数', '购买偏好': '按category汇总card_after.amount', '付费频次': '按user_id计card_after支付记录数', '付费ARPU': '当前缺全体有效用户分母', '人均付费金额': '支付额/当前不同付费user_id数', '日均付费金额': '最大与最小支付日期相差天数加1（含首尾）', '单次付费金额': '支付额/支付记录数', '金额区间分布': '[0,20)、[20,40)统计支付记录数'}
    for metric, method in expected_methods.items():
        assert metric in accepted['body'] and method in accepted['body']
    assert '第一种顺序' not in accepted['body'] and '无对照不能证明省钱卡刺激效果' in accepted['body']
    message = next((m for m in reversed(load_session(loop.session_id)['messages']) if m.get('answer_ref')))
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    app = create_app()
    app.config['agent_manager'] = AgentManager(client_factory=lambda **kw: object(), auxiliary_client_factory=lambda: object())
    with app.test_client() as http:
        cold = http.get('/api/sessions/' + loop.session_id).get_json()
    assert any((m.get('answer_ref') == message['answer_ref'] and m['content'] == accepted['body'] for m in cold['messages']))
    assert read_answer(loop.session_id, message['answer_ref']) == accepted


@pytest.mark.parametrize("choice,net",[(0,96),(1,86),(None,None)])
def test_rehearsal_accounting_uses_host_cost_options_actual_sums_and_skip_gap(engine,choice,net):
    from scripts.testing.run_p7_browser_rehearsal import _write_fixtures,P4_REQUESTS
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,cfg=engine
    cfg.workspace_resolved.joinpath("inbox").mkdir(parents=True,exist_ok=True);_write_fixtures(cfg.workspace_resolved.parent)
    costs=['coupon_cost'] if choice==0 else ['coupon_cost','channel_cost']
    client=_AccountingModel('ic_promo',net=net,costs=costs,
        actions=_accounting_actions('ic_promo',source='F-PROMO.csv'))
    source=cfg.workspace_resolved/'inbox/F-PROMO.csv'
    loop.client=client;loop.auxiliary_llm_client=client
    events=observed_events(loop,'stream_turn',"【M06-TYPED】"+P4_REQUESTS["M06-TYPED"][0])
    assert len([e for e in events if e["type"]=="suspended"])==1,events
    record=confirmation_runtime.confirmation_service(loop).checkpoint(loop.session_id)
    assert [json.loads(o.value)["cost_columns"] for o in record.options if o.value!="unconfirmed"]==[["coupon_cost"],["coupon_cost","channel_cost"]]
    assert record.resolution_params["measurement_mapping"]["dataset"]=="ic_promo"
    value=record.options[choice].value if choice is not None else "skipped"
    # Suspension closes the original response; reissue the same approved raw
    # aggregation only after the actual public card transition.
    client.actions = [_accounting_actions('ic_promo', continuation=True)[-1]]
    events=observed_events(loop,'resume_turn_streaming',record.confirmation_id,value,expected_version=record.version,idempotency_key="cost-choice")
    assert not [e for e in events if e["type"]=="error"],events
    accepted=read_answer(loop.session_id,load_session(loop.session_id)["messages"][-1]["answer_ref"])
    roots=[r for r in accepted["source_snapshot"]["requirements"] if r.get("request_root")
           and r["text"]=="【M06-TYPED】"+P4_REQUESTS["M06-TYPED"][0]]
    assert len(roots)==1
    req=roots[0]
    status=next(o["status"] for o in accepted["requirement_outcomes"] if o["requirement_id"]==req["id"])
    published={t["ref"] for t in accepted["render_trace"] if t["kind"]=="claim"
               and t["disposition"]=="accepted" and req["id"] in t["requirement_ids"]}
    owned=[c for c in accepted["source_snapshot"]["claims"] if c["id"] in published
           and c["target"].get("statistic")=="accounting_net"
           and c["target"].get("source_message_ref")==req["source_turn"]]
    if net is None:
        assert not owned and status!="answered"
    else:
        assert len(owned)==1 and float(owned[0]["value"])==net
        assert owned[0]["basis_refs"] and status=="answered"
        claim=owned[0]
        costs=["coupon_cost"] if choice==0 else ["coupon_cost","channel_cost"]
        assert claim["target"]["tool"]=="transform_data" and claim["scope"]["dataset"]=="ic_promo"
        assert claim["derivation"]["operator"]=="confirmed_sum_difference"
        assert claim["derivation"]["formula"]=={"schema_version":"metric_scope_formula.v1",
            "dataset":"ic_promo","effect_column":"incremental_revenue","cost_columns":costs}
        assert [b["result_path"] for b in claim["basis_refs"]]==[
            ["measurement_records",0,column+"_sum"] for column in ["incremental_revenue"]+costs]
        receipts={r["id"]:r for r in loop.context.analysis_state.tool_receipts}
        assert all(b["tool_name"]=="transform_data" and b["session_id"]==loop.session_id
                   and receipts[b["receipt_id"]]["arguments"]["operation"]=="group_aggregate"
                   for b in claim["basis_refs"])
        assert claim["unit"] is None and has_numeric_literal(accepted["body"],net)
        _assert_accounting_originals(loop,cfg,accepted,dataset='ic_promo',net=net,costs=costs,
            confirmation_id=record.confirmation_id,response_id='cost-choice',
            sums={'incremental_revenue':110,'coupon_cost':14,'channel_cost':10})


def test_rehearsal_accounting_reuses_same_data_and_reasks_after_real_reload(engine):
    from scripts.testing.run_p7_browser_rehearsal import _write_fixtures,P4_REQUESTS
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,cfg=engine
    cfg.workspace_resolved.joinpath("inbox").mkdir(parents=True,exist_ok=True);_write_fixtures(cfg.workspace_resolved.parent)
    costs=['coupon_cost','channel_cost']
    client=_AccountingModel('ic_promo',net=86,costs=costs,
        actions=_accounting_actions('ic_promo',source='F-PROMO.csv'))
    source=cfg.workspace_resolved/'inbox/F-PROMO.csv'
    loop.client=client;loop.auxiliary_llm_client=client
    observed_events(loop,'stream_turn',"【M06-TYPED】"+P4_REQUESTS["M06-TYPED"][0])
    first=confirmation_runtime.confirmation_service(loop).checkpoint(loop.session_id)
    observed_events(loop,'resume_turn_streaming',first.confirmation_id,first.options[1].value,expected_version=first.version,idempotency_key="first")
    original_source=first.resolution_params['measurement_mapping']['source_message_ref']
    original_identity=deepcopy(loop.context.workspace._publication_data_identity('ic_promo'))
    client=_AccountingModel('ic_promo',net=86,costs=costs,mapping_source=original_source,
        actions=_accounting_actions('ic_promo',continuation=True))
    loop.client=client;loop.auxiliary_llm_client=client
    events=observed_events(loop,'stream_turn',"【M06-TYPED-REUSE】"+P4_REQUESTS["M06-TYPED-REUSE"][0])
    assert not [e for e in events if e["type"] in {"error","suspended"}],events
    answer=read_answer(loop.session_id,load_session(loop.session_id)["messages"][-1]["answer_ref"])
    assert any(c["target"].get("statistic")=="accounting_net" and float(c["value"])==86 for c in answer["source_snapshot"]["claims"])
    assert loop.context.workspace._publication_data_identity('ic_promo')==original_identity
    _assert_accounting_originals(loop,cfg,answer,dataset='ic_promo',net=86,costs=costs,
        confirmation_id=first.confirmation_id,response_id='first',identity=original_identity,
        sums={'incremental_revenue':110,'coupon_cost':14,'channel_cost':10})
    client=_AccountingModel('ic_promo',net=96,costs=costs,
        actions=_accounting_actions('ic_promo',source='F-PROMO-V2.csv',reload=True))
    source=cfg.workspace_resolved/'inbox/F-PROMO-V2.csv'
    loop.client=client;loop.auxiliary_llm_client=client
    events=observed_events(loop,'stream_turn',"【M06-TYPED-CHANGE】"+P4_REQUESTS["M06-TYPED-CHANGE"][0])
    assert len([e for e in events if e["type"]=="suspended"])==1,events
    current=confirmation_runtime.confirmation_service(loop).checkpoint(loop.session_id)
    assert current.data_version!=first.data_version and current.confirmation_id!=first.confirmation_id
    client.actions=[_accounting_actions('ic_promo',continuation=True)[-1]]
    events=observed_events(loop,'resume_turn_streaming',current.confirmation_id,current.options[1].value,expected_version=current.version,idempotency_key="new-version")
    answer=read_answer(loop.session_id,load_session(loop.session_id)["messages"][-1]["answer_ref"])
    assert any(c["target"].get("statistic")=="accounting_net" and float(c["value"])==96 for c in answer["source_snapshot"]["claims"]),events
    _assert_accounting_originals(loop,cfg,answer,dataset='ic_promo',net=96,costs=costs,
        confirmation_id=current.confirmation_id,response_id='new-version',
        sums={'incremental_revenue':120,'coupon_cost':14,'channel_cost':10})


def test_rehearsal_window_replacement_withdrawal_compaction_and_followup_keep_source_identity(engine):
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient,RunTrace,_write_fixtures,P4_REQUESTS
    from data_agent.agent.compact import compact_history,CompactState
    from data_agent.session.history import load_session,save_session,load_canonical_history
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.requirements import project_requirements
    loop,cfg=engine
    cfg.workspace_resolved.joinpath("inbox").mkdir(parents=True,exist_ok=True);_write_fixtures(cfg.workspace_resolved.parent)
    from tests.support.publication_runtime import _NativeProductModel,NativeRewriteModel
    from data_agent.agent.publication.contracts import encode
    alias='lifecycle_sales'
    params={'name':alias,'date_col':'date','metrics':'amount','period_a':'2026-09-01~2026-09-07','period_b':'2026-09-01~2026-09-30'}
    first_text='【INTENT-05】'+P4_REQUESTS['INTENT-05'][0]
    first_client=_NativeProductModel(first_text,alias,'compare_periods',params,[],
        [('load_data',{'source':'F-SALES.csv','name':alias}),('start_analysis',{'datasets':[alias]})],
        expected_result_available=False, batch_actions=True,
        
        terminal_content=[{'purpose':'limitation','text':'原数据不能给出所需复购率；七日原记录金额保持，缺口不补零。'}])
    first_client.coalesce_tools = {'load_data','start_analysis','compare_periods'}
    loop.client=first_client;loop.auxiliary_llm_client=first_client
    events=observed_events(loop,'stream_turn',first_text);assert not [e for e in events if e['type'] in {'error','suspended'}],events
    state=loop.context.analysis_state
    reference=load_session(loop.session_id)['messages'][-1]['answer_ref'];original_answer=read_answer(loop.session_id,reference)
    owner=next(r for r in state.answer_requirements if r.get('request_root'))
    original_source=(owner['id'],owner['source_message_ref'],owner['source_start'],owner['source_end'])
    second_text='【INTENT-05-CHANGE】'+P4_REQUESTS['INTENT-05-CHANGE'][0]
    withdrawn={'datasets':[alias],'metrics':['income7','repurchase_rate'],'parameters':{'window_days':7}}
    second_client=_NativeProductModel(second_text,alias,'compare_periods',params,[],
        [('continue_analysis',{}),('withdraw_current_analysis',{'scope':withdrawn})],
        batch_actions=True,
        )
    second_client.coalesce_tools = {'continue_analysis','withdraw_current_analysis','compare_periods'}
    loop.client=second_client;loop.auxiliary_llm_client=second_client
    events=observed_events(loop,'stream_turn',second_text);assert not [e for e in events if e['type'] in {'error','suspended'}],events
    second_ref=load_session(loop.session_id)['messages'][-1]['answer_ref'];accepted=read_answer(loop.session_id,second_ref)
    changes=owner['business_changes'];assert any(c['operation']=='withdraw' and c['scope']==withdrawn for c in changes)
    current=next(r for r in accepted['source_snapshot']['requirements'] if r.get('request_root') and r['text']==second_text)
    assert current['business_context']['owner_id']==owner['id']
    assert any(c['value']==120 and c['basis_refs'][0]['result_path']==['metrics','amount','exact_aggregates','period_b'] for c in accepted['source_snapshot']['claims'])
    assert original_source==(owner['id'],owner['source_message_ref'],owner['source_start'],owner['source_end'])
    from data_agent.session.history import save_model_context
    base = load_canonical_history(loop.session_id)
    state = CompactState()
    compact_history(loop.session_id,SimpleNamespace(chat=lambda *a,**kw:SimpleNamespace(text='已经改变窗口；摘要不能恢复旧义务。')),base.messages,state)
    if state.has_compacted:
        save_model_context(loop.session_id, state, base)
    class ExactOriginalRewrite(_NativeProductModel):
        def __init__(self):
            super().__init__('',None,None,None,[],expected_root_kind='presentation')
            self.selected=[]
        def chat(self,messages,system='',tools=None,**kwargs):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=tools, **{k: v for k, v in kwargs.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            if is_publication_review(system):
                return super().chat(messages,system=system,tools=tools,**kwargs)
            from data_agent.llm.client import Response,ToolCall
            view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
            baseline=[b for b in view['reusable_answers'] if b['answer_id']==second_ref['answer_id']]
            slots=[slot for slot,answer_id in view['answer_slots'].items() if answer_id==second_ref['answer_id']]
            assert len(baseline)==1 and len(slots)==1
            if not view.get('rewrite_material'):self.selected.append(baseline[0]['answer_id'])
            return rewrite_response(view, source_answer=slots[0], audience='analyst', scope='turn', content=[], call_id='exact_original_rewrite')
    loop.client=ExactOriginalRewrite();loop.auxiliary_llm_client=loop.client
    events=observed_events(loop,'stream_turn','【INTENT-05-FOLLOW】'+P4_REQUESTS['INTENT-05-FOLLOW'][0])
    assert not [e for e in events if e['type'] in {'error','suspended'}],events
    latest=read_answer(loop.session_id,load_session(loop.session_id)['messages'][-1]['answer_ref'])
    assert loop.client.selected==[second_ref['answer_id']]
    assert {c['id'] for c in accepted['source_snapshot']['claims']}<={c['id'] for c in latest['source_snapshot']['claims']}
    assert read_answer(loop.session_id,reference)==original_answer and read_answer(loop.session_id,second_ref)==accepted
    assert original_source==(owner['id'],owner['source_message_ref'],owner['source_start'],owner['source_end'])


@pytest.mark.parametrize("fault",["none","unread_source","changed_dependency","tampered_receipt"])
def test_multi_input_python_field_uses_all_actual_dependencies_and_cannot_claim_unread_source(engine,fault):
    import pandas as pd
    loop,cfg=engine
    persist_original_data(loop,"costs",pd.DataFrame({"cost":[10,20]}))
    persist_original_data(loop,"unread",pd.DataFrame({"amount":[999]}))
    request(loop,"计算当前净额",{'kind': 'measurement', 'scope': {'datasets': ['unread'] if fault == 'unread_source' else ['orders','costs'], 'quantity': 'value','parameters':{'python_output':'net'}}})
    execute(loop,"describe_dataset",{"name":"orders"})
    rid,result=execute(loop,"run_python",{"code":"sales=get_dataset('orders')\ncosts=get_dataset('costs')\nresult={'net':float(sales['amount'].sum()-costs['cost'].sum())}\nresult",'inputs':['orders','costs'],'outputs':[{'key':'net','kind':'measurement'}]})
    if fault=="changed_dependency": external_source_write(loop,"costs",pd.DataFrame({"cost":[99]}))
    if fault=="tampered_receipt":
        receipt=loop.context.analysis_state.tool_receipts[-1]
        from data_agent.tools.file_ops import _safe_path
        _safe_path(receipt["detail_ref"]["path"]).write_text("{}",encoding="utf-8")
    snap=component_snapshot(loop);host=snap.as_dict();req=host["requirements"][0]
    body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));assert error is None
    if fault=="none":
        owned=[c for c in host["claims"] if c["id"] in req["claim_ids"]]
        assert len(owned)==1 and owned[0]["value"]==150
        assert set(owned[0]["basis_refs"][0]["data_identities"])=={"orders","costs"}
        assert loop._accepted_answer['requirement_outcomes'][0]['status']=='partial'
        assert owned[0]['target']['completion_gap']['status']=='evidence_insufficient'
    else:
        assert not req["claim_ids"] and loop._accepted_answer["requirement_outcomes"][0]["status"]!="answered"
        assert any(c["value"]==180 and c["target"].get("statistic")=="sum" for c in host["claims"])


@pytest.mark.parametrize("fault",["none","missing_source","changed_source","foreign_claim"])
def test_one_multisource_requirement_needs_every_current_source_and_retains_partial_facts(engine,fault):
    import pandas as pd
    loop,cfg=engine
    datasets=["orders","second","third"]
    for name,value in [("second",2),("third",3)]: persist_original_data(loop,name,pd.DataFrame({"amount":[value]}))
    request(loop,"分别计算三个来源的金额",[{"kind":"measurement","scope":{"datasets":[n],"metrics":["amount"],"quantity":"sum"}} for n in datasets])
    for name in datasets:
        if name!="third" or fault!="missing_source": execute(loop,"describe_dataset",{"name":name})
    if fault=="changed_source": external_source_write(loop,"third",pd.DataFrame({"amount":[99]}))
    snap=component_snapshot(loop);req=snap.as_dict()["requirements"][0]
    raw=draft(snap)
    if fault=="foreign_claim":
        value=json.loads(raw);value["sections"][0]["parts"].append({"kind":"claim","ref":"foreign"});raw=encode(value)
    body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(raw).get('sections', []))
    if fault=="foreign_claim":
        assert error is None
        assert any(t["ref"]=="foreign" and t["disposition"]=="rejected" for t in loop._accepted_answer["render_trace"])
        assert not any(t["ref"]=="foreign" and t["disposition"]=="accepted" for t in loop._accepted_answer["render_trace"])
        assert {c["value"] for c in snap.as_dict()["claims"] if c["id"] in req["claim_ids"]}=={180,2,3}
        return
    assert error is None
    owned=[c for c in snap.as_dict()["claims"] if c["id"] in req["claim_ids"]]
    assert {c["target"]["dataset"] for c in owned}==set(datasets if fault=="none" else datasets[:2])
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]==("answered" if fault=="none" else "partial")
    if fault!="none":
        assert any(d["datasets"]==["third"] for d in req["pending_deliveries"])
        assert "third" in body and any(c["value"]==180 for c in owned)


@pytest.mark.parametrize("datasets",[[],["orders","orders"],["orders",False],[""],[str(i) for i in range(17)]])
def test_multisource_selector_rejects_invalid_source_lists_atomically(engine,datasets):
    from data_agent.agent.publication.contracts import ContractError
    loop,_=engine
    with pytest.raises(ContractError): request(loop,"分别比较来源",{'kind': 'measurement', 'scope': {'datasets': datasets, 'quantity': 'rows'}})
    assert not loop.context.analysis_state.answer_requirements


def test_actual_compaction_restores_public_reply_export_without_expanding_model_history(engine, monkeypatch):
    from data_agent.agent.compact import CompactState, compact_history, model_context_messages
    from data_agent.session.history import save_session, load_canonical_history, load_session, branch_session, save_model_context
    from data_agent.session.public_messages import public_messages, assistant_replies
    loop, cfg = engine
    request(loop, '计算当前记录数', {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    execute(loop, 'describe_dataset', {'name': 'orders'})
    body, error = component_candidate(loop, snapshot=component_snapshot(loop), sections=_component_json.loads(draft(component_snapshot(loop))).get('sections', []))
    assert error is None
    message = {'role': 'assistant'}
    assert persist_component_answer(loop, message, body) is None
    first = load_canonical_history(loop.session_id).messages
    messages = first[:-1] + [{'role': 'system', 'content': 'execution detail'}] * 12 + first[-1:] + [{'role': 'user', 'content': '好的，继续。', 'request_id': 'short-followup'}, {'role': 'assistant', 'content': 'No new computation.', 'reply_id': 'short-reply'}]
    save_session(messages, loop.session_id, extra_meta={'publication_schema': CURRENT_ANSWER_SCHEMA})
    before = load_canonical_history(loop.session_id)
    client = SimpleNamespace(chat=lambda **kw: SimpleNamespace(text='describe_dataset 已执行。'))
    state = CompactState()
    compacted = compact_history(loop.session_id, client, before.messages, state)
    save_model_context(loop.session_id, state, before)
    current = load_canonical_history(loop.session_id)
    assert current.messages[-2:] == messages[-2:]
    assert current == before and len(compacted) < before.message_count
    assert load_session(loop.session_id)['summary'] == '计算当前记录数'
    public = public_messages(load_session(loop.session_id)['messages'], loop.session_id)
    assert public == public_messages(before.messages, loop.session_id)
    reply = next((r for r in assistant_replies(public, loop.session_id) if r.get('answer_ref')))
    whole_text='\n\n'.join(m.get('content','') for m in public if isinstance(m.get('content'),str))
    assert body in whole_text and '计算当前记录数' in whole_text
    assert 'Context compressed at turn boundary' not in whole_text
    assert load_canonical_history(loop.session_id) == current
    child = branch_session(loop.session_id)
    assert child['success']
    child_public = public_messages(load_session(child['session_id'])['messages'], child['session_id'])
    assert any((m.get('content') == body for m in child_public))
    assert not any((m.get('answer_ref') for m in child_public))
    state.covered_sha256 = 'sha256:' + '0' * 64
    save_model_context(loop.session_id, state, before)
    from data_agent.session.history import load_model_context
    assert model_context_messages(current.messages, load_model_context(loop.session_id)) == before.messages
    assert load_canonical_history(loop.session_id) == before


@pytest.mark.parametrize("loaded",[False,True])
def test_natural_consultation_keeps_history_without_reusing_old_results_as_facts(engine,loaded):
    from pathlib import Path
    from data_agent.agent.loop import AgentLoop
    from data_agent.llm.client import Response,ToolCall
    from data_agent.session.history import load_session
    fixture=json.loads((Path(__file__).parent/"fixtures/p5-classification-20261008.json").read_text(encoding="utf-8"))
    archived=next(c for c in fixture["cases"] if c["case"]=="M01")
    aux=SimpleNamespace(manages_request_timeout=True,chat=lambda *a,**k:Response(text=archived["visible_json"]))
    from tests.support.publication_runtime import _NativeProductModel
    class Consultation(_NativeProductModel):
        def __init__(self):
            super().__init__('先准备用户唯一标识、订单时间与业务事件字段；按首单或活跃口径分别构建cohort，比较观察窗口，注意未成熟队列与因果限制。',None,None,None,[])
            self.inputs=[]
        def chat(self,messages,system='',**kw):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=kw.get('tools'), **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            if not is_publication_review(system):self.inputs.append(deepcopy((messages,system)))
            return super().chat(messages,system=system,**kw)
    main=Consultation()
    loop=engine[0] if loaded else AgentLoop(client=main,session_id="empty_consultation",auxiliary_llm_client=aux)
    loop.client=main;loop.auxiliary_llm_client=main
    loop.messages=[{"role":"assistant","content":"旧数据结果 amount_sum=120，D30=999"}]
    declare_review_original(loop,original=archived["input"])
    result=loop.run_turn_structured(archived["input"])
    assert hasattr(result,"content") and "用户唯一标识" in result.content
    assert len(main.inputs)==1
    assert all(any("amount_sum=120" in m.get('content','') for m in messages)
               for messages,_ in main.inputs)
    assert not has_numeric_literal(result.content,'120') and not has_numeric_literal(result.content,'999')
    assert not loop.context.analysis_state.tool_receipts
    assert not loop.context.analysis_state.pending_confirmations
    assert loop._accepted_answer["source_snapshot"]["mode"]=="consultation"
    assert loop._accepted_answer["source_snapshot"]["claims"]==[]
    assert load_session(loop.session_id)["messages"][-1]["context_kind"]=="knowledge"
    assert loop.messages[0]["content"].startswith("旧数据结果")


def test_context_kind_does_not_filter_original_provider_history(engine):
    loop,_=engine
    loop.messages=[{"role":"user","content":"知识问题","context_kind":"knowledge","request_id":"k0"},
                   {"role":"assistant","content":"允许的知识说明","context_kind":"knowledge"},
                   {"role":"assistant","content":"旧分析数值999"},
                   {"role":"user","content":"解释这个概念","request_id":"k1"}]

    projected=loop._provider_messages()
    assert [m["content"] for m in projected]==["知识问题","允许的知识说明","旧分析数值999","解释这个概念"]
    assert len(loop.messages)==4


@pytest.mark.parametrize("streaming",[False,True])
def test_semantic_mapping_schedules_current_formula_before_any_model_computation(engine,monkeypatch,streaming):
    import pandas as pd

    from data_agent.agent.confirmation.models import SuspendedForConfirmation
    from data_agent.agent.publication.contracts import encode
    loop,cfg=engine
    persist_original_data(loop,"orders",pd.DataFrame({"amount":[110],"coupon":[14],"channel":[10]}))
    content="请先确认当前版本的账面净收益公式，再计算"
    # The model proposes the actual public question. A classifier no longer
    # creates mandatory mappings or bypasses the normal first SDK round.
    mapping={'exact_span':'账面净收益','dataset':'orders','column':'amount','cost_scopes':[['coupon'],['coupon','channel']]}
    actions=[('start_analysis',{'datasets':['orders']}),
        ('ask_user_question',{'question':'请确认当前账面净收益公式','measurement_mapping':mapping})]
    loop.client=_NativeProductModel('',None,None,None,[],actions,
        )
    loop.client.coalesce_tools={'start_analysis','ask_user_question'}
    loop.auxiliary_llm_client=loop.client
    if streaming:
        events=observed_events(loop,'stream_turn',content);assert len([e for e in events if e["type"]=="suspended"])==1
        record=confirmation_runtime.confirmation_service(loop).checkpoint(loop.session_id)
    else:
        declare_review_original(loop,original=content)
        result=loop.run_turn_structured(content);assert isinstance(result,SuspendedForConfirmation)
        record=confirmation_runtime.confirmation_service(loop).get(loop.session_id,result.confirmation_id)
    formulas=[json.loads(o.value) for o in record.options if o.value!="unconfirmed"]
    assert formulas[1]["cost_columns"]==["coupon","channel"]
    assert record.data_version==loop.context.workspace.get_data_identity("orders")["version_id"]
    assert [r['tool_name'] for r in loop.context.analysis_state.tool_receipts]==['start_analysis']


def test_cost_formula_uses_current_response_and_waits_for_its_own_reload(engine):
    from data_agent.agent.local_analysis_permission import require_current_formula_source
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.llm.client import ToolCall
    from tests.support.publication_runtime import kernel_request_frame

    loop, _ = engine
    original = "请先确认当前版本的账面净收益公式，再计算"
    frame = kernel_request_frame(loop, ["ask_user_question"], original)
    require_current_formula_source(loop, frame, "orders")
    replacement = ToolCall("reload_orders", "reload_data", {"source": "orders.csv", "name": "orders"})
    current = kernel_request_frame(loop, ["ask_user_question", "reload_data"], original, proposed=[replacement])
    with pytest.raises(ContractError) as stale:
        require_current_formula_source(loop, frame, "orders")
    assert stale.value.code == "request_frame"
    with pytest.raises(ContractError) as pending:
        require_current_formula_source(loop, current, "orders")
    assert pending.value.code == "source_replacement_pending"
    assert pending.value.fault_scope == "call" and pending.value.recoverability == "correct_proposal"
    assert confirmation_runtime.confirmation_service(loop).checkpoint(loop.session_id) is None


def test_compacted_history_keeps_exact_originals_without_context_kind_filter(engine):
    from data_agent.agent.compact import compact_history,CompactState
    loop,_=engine
    loop.messages=[{"role":"user","content":"咨询：解释观察与因果区别","request_id":"k1","context_kind":"knowledge"},
        {"role":"assistant","content":"观察不能证明因果，下一步讨论对照方案。","context_kind":"knowledge"},
        {"role":"user","content":"原分析数据","request_id":"a1"},
        {"role":"assistant","content":"历史金额210和231，不是咨询事实"}]
    for i in range(16):loop.messages.extend([{"role":"user","content":"知识追问"+str(i),"request_id":"k"+str(i+2),"context_kind":"knowledge"},
        {"role":"assistant","content":"说明"+str(i),"context_kind":"knowledge"}])
    from data_agent.session.history import save_session, load_canonical_history, save_model_context
    save_session(loop.messages, loop.session_id)
    base = load_canonical_history(loop.session_id)
    state = CompactState()
    compact_history(loop.session_id,SimpleNamespace(chat=lambda *a,**kw:SimpleNamespace(text="混合摘要含210和231")),base.messages,state)
    save_model_context(loop.session_id, state, base)
    loop.messages.append({"role":"user","content":"继续讨论对照方案","request_id":"current"})

    projected=encode(loop._provider_messages())
    assert "继续讨论对照方案" in projected and "Generated summary is reference material" in projected
    original = load_canonical_history(loop.session_id).messages
    assert original[1]['content']=="观察不能证明因果，下一步讨论对照方案。"
    assert original[3]['content']=="历史金额210和231，不是咨询事实"


def test_style_followup_cannot_execute_unrequested_totals_and_only_publishes_original_facts(engine, monkeypatch):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    loop, _ = engine
    first = '报告当前订单数'
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    loop.client = AppClient(loop, 'describe_dataset', {'name': 'orders'})
    loop.auxiliary_llm_client = loop.client
    declare_review_original(loop, original=first)
    loop.run_turn_structured(first)
    original = read_answer(loop.session_id, load_session(loop.session_id)['messages'][-1]['answer_ref'])
    business = loop.context.analysis_state.active_business_requirement_id
    original_business = deepcopy(next((r for r in loop.context.analysis_state.answer_requirements if r['id'] == business)))
    current = '好的，继续解释'
    from tests.support.publication_runtime import NativeRewriteModel
    from data_agent.llm.client import Response, ToolCall

    class Style(NativeRewriteModel):
        proposed = False

        def chat(self, messages, system='', **kw):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=kw.get('tools'), **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            if not is_publication_review(system) and (not self.proposed):
                self.proposed = True
                return Response(tool_calls=[ToolCall('unrequested_total', 'run_python', {'code': "df=get_dataset('orders');result={'unrequested_total':999}", 'inputs': ['orders'], 'outputs': [{'key': 'unrequested_total', 'kind': 'measurement'}]})])
            return super().chat(messages, system=system, **kw)
    loop.client = Style()
    loop.auxiliary_llm_client = loop.client
    before = len(loop.context.analysis_state.tool_receipts)
    declare_review_original(loop, original=current)
    loop.run_turn_structured(current)
    answer = read_answer(loop.session_id, load_session(loop.session_id)['messages'][-1]['answer_ref'])
    assert len(loop.context.analysis_state.tool_receipts) == before
    assert any((m.get('tool_issue', {}).get('code') == 'tool_not_offered' for m in loop.messages))
    assert loop.context.analysis_state.active_business_requirement_id == business
    assert next((r for r in loop.context.analysis_state.answer_requirements if r['id'] == business)) == original_business
    root = next((r for r in loop.context.analysis_state.answer_requirements if r.get('request_root') and r['original_text'] == current))
    assert not root.get('business_request') and (not root.get('business_requirement_id'))
    assert {t['ref'] for t in answer['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted'} == {t['ref'] for t in original['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted'}
    assert not has_numeric_literal(answer['body'], '999')


def _promotion_cost_author(frozen, wrong_metric=False, preview_before_card=False):
    from data_agent.llm.client import Response, ToolCall

    source = 'M01-sales'
    registration = ('start_analysis', {'datasets': [source]})
    total = ('describe_dataset', {'name': source, 'record_count': wrong_metric,
                                 'sum_columns': [] if wrong_metric else ['amount']})
    limit = '目前只有销售金额。渠道及代金券成本和净收益尚未计算，判断促销的增量效果仍缺反事实证据。'

    class Author(_NativeProductModel):
        proposed = False
        preview_sent = False
        load_proposed = False

        def chat(self, messages, system='', tools=None, **kwargs):
            if '</accepted_answer_contract>\n' in system and not self.proposed:
                offered={(tool.get('function') or tool)['name'] for tool in tools or []}
                wanted={'load_data','ask_user_question','start_analysis','describe_dataset'}|({'preview_data'} if preview_before_card else set())
                if missing:=sorted(wanted-offered):
                    return Response(tool_calls=[ToolCall('cost_discover_'+missing[0],'tool_search',{'keyword':missing[0]})])
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                ticket,=[row for row in view['current_uploads']['uploads'] if row['filename']=='M01-sales.csv']
                load=('load_data',{'source':'upload:'+ticket['upload_id'],'name':source})
                if preview_before_card and not self.preview_sent:
                    self.preview_sent = True
                    self.load_proposed=True
                    return Response(tool_calls=[
                        ToolCall('original_load',load[0],load[1]),
                        ToolCall('early_register',*registration),
                        ToolCall('early_preview','preview_data',{'name':source,'n':10})])
                if not self.load_proposed:
                    self.load_proposed=True
                    return Response(tool_calls=[ToolCall('original_load',load[0],load[1])])
                self.proposed = True
                choices = [{'value': value, 'label': meaning} for value, meaning in (
                    ('coupon_only', '仅扣除代金券成本'), (frozen['response'], '同时扣除代金券成本和渠道成本'))]
                # Turn 2's frozen card is a free-text question, not a formula
                # mapping: the source here is M01-sales, which carries no cost
                # columns. The formula mapping belongs to the M06-promo turn.
                question = ('ask_user_question', {'question': '净收益采用哪项成本口径？',
                    'confirmation_type': 'metric_scope', 'blocking_reason': '是否同时扣除渠道成本会改变净收益口径。',
                    'options': choices})
                calls=[question,registration,total]
                return Response(tool_calls=[ToolCall(f'original_cost_{i}',name,args)
                    for i,(name,args) in enumerate(calls)])
            return super().chat(messages, system=system, tools=tools, **kwargs)

    author = Author('', None, None, None, [], [registration, total], batch_actions=True,
        terminal_content=[{'purpose': 'limitation', 'text': limit}],
        product_filters=[{'kind': 'claim', 'tool': 'describe_dataset', 'quantity': 'sum'}])
    reviewer = _NativeProductModel('', None, None, None, [],
        expected_result_available=False,
        )
    reviewer.review_texts.add(limit)
    return author, reviewer


@pytest.mark.parametrize('wrong_metric', [False, True])
@pytest.mark.parametrize('exact_discovery', [False, True])
def test_original_promotion_choice_preserves_sales_total_and_missing_inputs(http_engine, tmp_path, wrong_metric, exact_discovery):
    import io
    from pathlib import Path
    from scripts.testing.run_p08_http_matrix import _choice
    from scripts.testing.run_p08_real_matrix import _write_fixtures
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.test_shared_contract_normal_chains import _app, _events

    matrix = json.loads(Path('scripts/testing/p08_real_matrix_contract.json').read_text('utf-8'))
    scenario = matrix['scenario_inputs']['M06']
    original = scenario['prompts'][1]
    frozen = scenario['confirmations']['2']
    inputs = tmp_path / 'matrix'
    inputs.mkdir()
    _write_fixtures(inputs)
    author, reviewer = _promotion_cost_author(frozen, wrong_metric=wrong_metric,
                                             preview_before_card=not wrong_metric and not exact_discovery)
    reviewer.review_originals.add(original)
    expanded_contracts = []
    if exact_discovery:
        from types import SimpleNamespace as NS
        from data_agent.llm.client import LLMClient
        from data_agent.llm.request_policy import ONE_SHOT
        from tests.test_unknown_first_answer_review import _sdk_transport

        delegate = _sdk_transport(author)
        requested = False

        def transport(**kwargs):
            nonlocal requested
            tools = {t['function']['name']: t['function']['parameters'] for t in kwargs.get('tools', ())}
            if 'tool_search' in tools and 'ask_user_question' in tools:
                scope = tools['ask_user_question']['properties']['measurement_mapping']
                if not requested:
                    # This original has a current upload. Its typed card is
                    # offered immediately and remains available after discovery.
                    assert {'object', 'string'} <= {option.get('type') for option in scope['anyOf']}
                    requested = True
                    call = NS(index=0, id='discover_confirmation', function=NS(name='tool_search',
                        arguments=json.dumps({'keyword': 'ask_user_question'})))
                    assert kwargs['stream']
                    return iter([NS(choices=[NS(delta=NS(content=None, tool_calls=[call]), finish_reason='tool_calls')])])
                if not expanded_contracts:
                    assert 'anyOf' in scope
                    expanded_contracts.append(scope)
            return delegate(**kwargs)

        author = LLMClient(model_id='private/confirmation-discovery', max_tokens=65536,
                           transport=transport, request_policy=ONE_SHOT)
    app, manager = _app(author, reviewer)
    sid = 'm06_original_cost_choice'
    with app.test_client() as http:
        upload = http.post('/api/upload', data={'file': (io.BytesIO((inputs / 'M01-sales.csv').read_bytes()),
                                                        'M01-sales.csv')}, content_type='multipart/form-data')
        first = _events(http.post('/api/chat', json={'session_id': sid, 'message': original,
                                                     'uploads': [upload.get_json()]}))
        (tmp_path / 'm06-cost-first.json').write_text(json.dumps(first, ensure_ascii=False), 'utf-8')
        card, = [data for name, data in first if name == 'suspended']
        assert bool(expanded_contracts) is exact_discovery
        assert _choice(card, frozen) == frozen['response']
        loop = manager.get(sid)
        before=loop.context.analysis_state.tool_receipts
        assert len([r for r in before if r['tool_name']=='load_data'])==1
        early_reads = [r for r in before if r['tool_name'] == 'preview_data']
        assert not any(r['tool_name'] in {'describe_dataset', 'run_python', 'transform_data'} for r in before)
        expected_violation = not wrong_metric and not exact_discovery
        assert len(early_reads) == int(expected_violation)
        if early_reads:
            preview, = early_reads
            assert preview['tool_call_id'] == 'early_preview'
            assert preview['arguments'] == {'name': 'M01-sales', 'n': 10}
            load, = [r for r in before if r['tool_name'] == 'load_data']
            assert load['arguments']['source'] == 'upload:' + upload.get_json()['upload_id']
            assert preview['data_identities']['M01-sales']['version_id'] == loop.context.workspace._publication_data_identity('M01-sales')['version_id']
        calls = [event['name'] for kind, event in first if kind == 'tool_call']
        assert ('preview_data' in calls[:calls.index('ask_user_question')]) == expected_violation
        (tmp_path / 'cost-card-order.json').write_text(json.dumps({
            'original': original, 'ticket': upload.get_json(), 'card': card,
            'calls_before_suspension': calls, 'preview_receipts': early_reads,
            'pre_card_order': 'failed' if early_reads else 'passed',
            'reason': '读取已授权，作者在确认成本口径前预览。' if early_reads else '出卡前无预览或统计。',
        }, ensure_ascii=False), encoding='utf-8')
        resumed = _events(http.post('/api/chat/resume', json={'session_id': sid,
            'confirmation_id': card['confirmation_id'], 'expected_version': card['version'],
            'idempotency_key': 'm06_first_cost', 'user_response': frozen['response']}))
        (tmp_path / 'm06-cost-events.json').write_text(json.dumps([first, resumed], ensure_ascii=False), 'utf-8')
        assert [data['status'] for name, data in resumed if name == 'turn_end'] == ['completed'], resumed
    message = next(m for m in reversed(load_session(sid)['messages']) if m.get('answer_ref'))
    accepted = read_answer(sid, message['answer_ref'])
    record = confirmation_runtime.confirmation_service(loop).get(sid, card['confirmation_id'])
    assert record.response == frozen['response'] and record.response_id == 'm06_first_cost'
    claims = accepted['source_snapshot']['claims']
    published = {row['ref'] for row in accepted['render_trace']
                 if row['kind'] == 'claim' and row['disposition'] == 'accepted'}
    shown = [c for c in claims if c['id'] in published]
    sales = [c for c in shown if c['value'] == 120 and c['unit'] is None and c['target'].get('metric') == 'amount']
    # The negative author asks only for rows, never for the amount SUM.
    assert bool(sales) is not wrong_metric
    assert all(c['target'].get('statistic')=='sum' for c in sales)
    if wrong_metric:
        rows=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='describe_dataset']
        assert rows and all(r['arguments']['record_count'] and r['arguments']['sum_columns']==[] for r in rows)
        assert not any(c['id'] in published and c['target'].get('statistic')=='rows' for c in claims)
    assert not any(c['target'].get('statistic')=='rows' for c in shown)
    assert not any(c['target'].get('statistic') == 'accounting_net' for c in shown)
    assert '尚未计算' in accepted['body'] and '缺反事实证据' in accepted['body']


@pytest.mark.parametrize('composer_footer', [False, True], ids=['exact-http', 'browser-composer'])
@pytest.mark.parametrize('author_route',['matrix_sdk','browser_script_sdk'])
def test_original_m06_five_prompts_and_three_cards_share_one_session(http_engine, tmp_path, composer_footer,author_route):
    import hashlib
    import io
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app
    from scripts.testing.run_p08_http_matrix import _choice
    from scripts.testing.run_p08_real_matrix import _write_fixtures
    from tests.support.n2_browser_author import M06MatrixAuthor
    from tests.test_n2_multiturn_context import fixed_client
    from tests.test_shared_contract_normal_chains import _events, _cold_refresh_answer

    _, cfg = http_engine
    spec=M06MatrixAuthor().spec
    if author_route=='matrix_sdk':
        author=M06MatrixAuthor()
    else:
        from scripts.testing.run_p7_browser_rehearsal import ScriptedClient,RunTrace
        from data_agent.llm.client import StreamComplete
        browser=ScriptedClient(RunTrace(tmp_path))
        reviewer=ScriptedClient(RunTrace(tmp_path))
        class BrowserSDKAuthor:
            def chat(self,messages,system='',tools=None):
                if '</accepted_answer_contract>\n' in system:
                    response,=[event.response for event in browser.stream_chat_structured(
                        messages,system=system,tools=tools) if isinstance(event,StreamComplete)]
                    return response
                return reviewer.chat(messages,system=system,tools=tools)
        author=BrowserSDKAuthor()
    dispatches = []
    client = fixed_client(author, dispatches)
    app = create_app()
    manager = AgentManager(client_factory=lambda **_: client, auxiliary_client_factory=client.for_purpose)
    app.config['agent_manager'] = manager
    inputs = tmp_path / 'original-inputs'
    inputs.mkdir()
    _write_fixtures(inputs)
    sid = 'm06_five'
    staged = {s['before_prompt']: s['fixtures'] for s in spec['upload_stages']}
    answers, cards, sent_requests = [], {}, []
    with app.test_client() as http:
        for number, original in enumerate(spec['prompts'], 1):
            uploads = []
            for filename in staged.get(number, []):
                raw = (inputs / filename).read_bytes()
                ticket = http.post('/api/upload', data={'file': (io.BytesIO(raw), filename)},
                                   content_type='multipart/form-data')
                assert ticket.status_code == 200
                assert ticket.get_json()['sha256'] == 'sha256:' + hashlib.sha256(raw).hexdigest()
                uploads.append(ticket.get_json())
            sent = original
            if composer_footer:
                for filename in staged.get(number, []):
                    footer = '分析文件: ' + filename
                    if footer not in sent.splitlines():
                        sent += '\n' + footer
            sent_requests.append(sent)
            events = _events(http.post('/api/chat', json={'message': sent, 'session_id': sid, 'uploads': uploads}))
            (tmp_path / f'turn-{number}.json').write_text(json.dumps(events, ensure_ascii=False), 'utf-8')
            suspended = [r for e, r in events if e == 'suspended']
            if frozen := spec['confirmations'].get(str(number)):
                card, = suspended
                choice = _choice(card, frozen)
                assert choice
                warm = manager.get(sid)
                if number == 2:
                    root = next(r for r in warm.context.analysis_state.answer_requirements
                                if r.get('request_root') and r['original_text'] == sent)
                    assert warm.context.workspace._publication_dataset_exists('M01-sales')
                    assert len([r for r in warm.context.analysis_state.tool_receipts
                        if r.get('request_requirement_id')==root['id'] and r['tool_name']=='load_data'])==1
                    assert not root.get('business_request')
                    assert not [r for r in warm.context.analysis_state.tool_receipts
                                if r.get('request_requirement_id')==root['id'] and r['tool_name'] in {'describe_dataset','transform_data','run_python'}]
                manager.remove(sid)
                current = http.get('/api/sessions/' + sid).get_json()['active_confirmation']
                assert (current['confirmation_id'], current['version'], current['options']) == (
                    card['confirmation_id'], card['version'], card['options'])
                resume = {'session_id': sid, 'confirmation_id': card['confirmation_id'],
                          'expected_version': card['version'], 'user_response': choice,
                          'idempotency_key': f'matrix_{number}'}
                events = _events(http.post('/api/chat/resume', json=resume))
                (tmp_path / f'resume-{number}.json').write_text(json.dumps(events, ensure_ascii=False), 'utf-8')
                assert manager.get(sid) is not warm
                stored = confirmation_runtime.confirmation_service(manager.get(sid)).get(sid, card['confirmation_id'])
                assert stored.response_id == resume['idempotency_key'] and stored.response == choice
                cards[number] = stored
            else:
                assert not suspended
            end, = [r for e, r in events if e == 'turn_end']
            assert end['status'] == 'completed', events
            message, = [m for m in load_session(sid)['messages'] if m.get('answer_ref')
                        and m.get('reply_id') == end['reply_id']]
            answer = read_answer(sid, message['answer_ref'])
            assert answer['body'] == end['reply_content'] and answer['audit_status'] == 'reviewed'
            assert sent in [r['source_request'] for r in answer['source_snapshot']['requirements'] if r.get('request_root')]
            answers.append((message, answer))
            if number in cards:
                request_count = len(dispatches)
                receipts = tuple(manager.get(sid).context.analysis_state.tool_receipts)
                repeated = _events(http.post('/api/chat/resume', json=resume))
                (tmp_path / f'replay-{number}.json').write_text(json.dumps(repeated, ensure_ascii=False), 'utf-8')
                replay, = [r for e, r in repeated if e == 'turn_end']
                assert replay['status'] == 'completed' and replay['reply_id'] == end['reply_id']
                assert replay['reply_content'] == answer['body']
                assert len(dispatches) == request_count
                assert tuple(manager.get(sid).context.analysis_state.tool_receipts) == receipts
                assert read_answer(sid, message['answer_ref']) == answer
            if number == 1:
                assert 'missing_orders' in answer['body'] and answer['body'].count('请上传') == 1
                assert not answer['source_snapshot']['claims'] and all(o['status'] != 'answered' for o in answer['requirement_outcomes'])
            elif number == 2:
                assert '120（单位未知）' in answer['body'] and '尚未计算' in answer['body'] and '缺反事实证据' in answer['body']
                assert not any(c['target'].get('statistic') == 'accounting_net' for c in answer['source_snapshot']['claims'])
            else:
                facts = [c for c in answer['source_snapshot']['claims'] if c['target'].get('statistic') == 'accounting_net']
                origin = cards[5 if number == 5 else 3]
                rendered = {t['ref'] for t in answer['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted'}
                selected = [c for c in facts if c['target'].get('dataset') == 'm06_promo' and c['id'] in rendered]
                assert selected, facts
                assert {(c['value'], c['unit'], c['derivation']['confirmation_id']) for c in selected} == {
                    ('96' if number == 5 else '86', None, origin.confirmation_id)}
                if number == 5:
                    prior_message, prior_answer = answers[3]
                    old_root, = [r for r in prior_answer['source_snapshot']['requirements']
                                 if r.get('request_root') and r['source_request'] == sent_requests[3]]
                    assert any(o['requirement_id'] == old_root['id'] and o['status'] == 'answered'
                               for o in prior_answer['requirement_outcomes'])
                    assert old_root['id'] not in {r['id'] for r in answer['source_snapshot']['requirements']}
                    current_root, = [r for r in answer['source_snapshot']['requirements']
                                     if r.get('request_root') and r['source_request'] == sent]
                    assert any(o['requirement_id'] == current_root['id'] and o['status'] == 'answered'
                               for o in answer['requirement_outcomes'])
                    assert '来源版本已变化' not in answer['body']
                    assert read_answer(sid, prior_message['answer_ref']) == prior_answer
    assert cards[3].data_version != cards[5].data_version
    assert len({card.confirmation_id for card in cards.values()}) == 3
    # Each original request receives one publication review, including the
    # missing-source answer and the requests that resume from a cost card.
    assert len([row for row in dispatches if row['purpose'] == 'publication_review']) == 5
    _cold_refresh_answer(cfg, sid, *answers[-1])
    (tmp_path / 'actual-sdk.json').write_text(json.dumps(dispatches, ensure_ascii=False), 'utf-8')


@pytest.mark.parametrize("ambiguous,restart,explicit,wrong_ticket",[
    (False,False,False,False), (True,False,False,False), (True,True,False,False),
    (True,False,True,False), (False,False,True,True),
])
def test_http_upload_alias_formula_resume_and_version_reconfirmation_use_same_objects(
        http_engine,tmp_path,ambiguous,restart,explicit,wrong_ticket):
    import io
    from scripts.testing.run_p08_real_matrix import _write_fixtures
    from data_agent.web.app import create_app
    from data_agent.session.run_state import RunStates
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,cfg=http_engine
    from pathlib import Path
    matrix = json.loads(Path('scripts/testing/p08_real_matrix_contract.json').read_text('utf-8'))
    original = matrix['scenario_inputs']['M06']['prompts']
    inputs = tmp_path / 'original-inputs'
    inputs.mkdir()
    _write_fixtures(inputs)
    def events(response):
        assert response.status_code==200,response.get_data(as_text=True)
        return [(block.split("\n",1)[0][7:],json.loads(block.split("\ndata: ",1)[1]))
                for block in response.get_data(as_text=True).split("\n\n") if block.startswith("event:")]
    app=create_app();app.config["agent_manager"]=SimpleNamespace(get_or_create=lambda **kw:loop,get=lambda sid:loop,runs=RunStates())
    previous=None;previous_answer=None;previous_reference=None
    original_ticket = None
    with app.test_client() as client, observe_review(lambda:loop.auxiliary_llm_client or loop.client):
        for index,(amount,expected) in enumerate([(110,86),(120,96)]):
            if index and ambiguous:
                from data_agent.session.uploads import bind_uploads_to_session,stage_bound_uploads
                other=client.post("/api/upload",data={"file":(io.BytesIO(b"amount\n9\n"),"other.csv")},content_type="multipart/form-data").get_json()
                stage_bound_uploads(loop,bind_uploads_to_session(loop.session_id,[other]))
                from tests.support.publication_runtime import native_operation_request, native_tool_receipt
                from data_agent.agent.context import use_agent_context
                with use_agent_context(loop.context):
                    native_operation_request(loop, '加载独立文件 other.csv 为 other。', ['load_data'])
                    receipt_id, loaded = native_tool_receipt(loop, 'registry', 'load_data',
                        {'source':'upload:' + other['upload_id'], 'name':'other'})
                    assert receipt_id and loaded['dataset'] == 'other', loaded
                    assert loop.context.workspace.get('other')['amount'].tolist() == [9]
            filename="M06-promo.csv" if index==0 else "M06-promo-v2.csv" if explicit else "unrelated-file-name.csv"
            source = inputs / ('M06-promo-v2.csv' if index else 'M06-promo.csv')
            response = client.post("/api/upload", data={"file": (io.BytesIO(source.read_bytes()), filename)},
                                   content_type="multipart/form-data")
            assert response.status_code == 200, response.get_json()
            uploaded = response.get_json()
            user=original[2] if index==0 else "新上传文件是同一业务对象新版，请重新确认账面净收益公式"
            if index and explicit:
                user=original[4]
            if index == 0:
                original_ticket = uploaded['upload_id']
            rejected = bool(index and wrong_ticket)
            ticket = original_ticket if rejected else uploaded['upload_id']
            actions=_accounting_actions('m06_promo',source='upload:' + ticket,reload=bool(index))
            if index == 0 and ambiguous and not explicit:
                actions.insert(0, ('load_data', {'source':'upload:' + ticket, 'name':'M06-promo'}))
            object_choice=bool(index and not explicit and ambiguous)
            def new_model():
                model_type=_UploadObjectAccountingModel if object_choice else _AccountingModel
                author = model_type('m06_promo',net=None if rejected else expected,costs=['coupon_cost','channel_cost'],
                    actions=[] if object_choice else actions)
                # The fixed reviewer accepts only the originals declared before dispatch (both requests of
                # the chain stay covered after the object choice and the restart).
                author.review_originals.update({*original[2:5], user, '加载独立文件 other.csv 为 other。'})
                if not object_choice:
                    from data_agent.llm.client import Response, ToolCall
                    dispatch = author.chat

                    def chat(messages, system='', tools=None, **kwargs):
                        # Dispatch the whole batch once; the base author then writes the terminal. Keeping the
                        # last action queued re-dispatched it every round until the round cap (~190 s per node).
                        if '</accepted_answer_contract>\n' in system and author.actions:
                            original_actions = list(author.actions)
                            offered = {tool.get('function', tool)['name'] for tool in tools}
                            assert {name for name, _ in original_actions} <= offered
                            author.actions = []
                            return Response(tool_calls=[ToolCall(f'formula_{i}', name, args)
                                                        for i, (name, args) in enumerate(original_actions)])
                        return dispatch(messages, system=system, tools=tools, **kwargs)

                    author.chat = chat
                author.coalesce_tools = frozenset(name for name, _ in actions)
                author.batch_actions = object_choice
                return author
            model=new_model();models=[model]
            loop.client=model;loop.auxiliary_llm_client=model
            before_receipts={r['id'] for r in loop.context.analysis_state.tool_receipts}
            suspended=events(client.post("/api/chat",json={"session_id":loop.session_id,"message":user,"uploads":[uploaded]}))
            if rejected:
                assert not [d for e, d in suspended if e == 'suspended']
                tail = loop.messages[max(i for i,m in enumerate(loop.messages) if m.get('role')=='user')+1:]
                refused, = [m for m in tail if m.get('name')=='reload_data']
                assert refused['tool_issue']['code']=='upload_object_ticket'
                for tool in ('ask_user_question','transform_data'):
                    stopped, = [m for m in tail if m.get('name')==tool]
                    assert json.loads(stopped['content'])['error_type']=='early_termination'
                assert not any(r['id'] not in before_receipts and r['tool_name'] in {'reload_data', 'transform_data'}
                               for r in loop.context.analysis_state.tool_receipts)
                from data_agent.session.workspace import Workspace
                persisted = Workspace()
                assert persisted.restore_persisted_snapshot(loop.session_id, 'm06_promo')
                assert persisted.get_data_identity('m06_promo')['version_id'] == previous.data_version
                assert read_answer(loop.session_id, previous_reference) == previous_answer
                # Recover in the same session using the named V2 ticket. The
                # new card and result must bind V2, and V1 stays cold-readable.
                rejected = False
                actions = _accounting_actions('m06_promo', source='upload:'+uploaded['upload_id'], reload=True)
                model = new_model()
                models.append(model)
                loop.client = loop.auxiliary_llm_client = model
                suspended = events(client.post('/api/chat', json={'session_id':loop.session_id,
                    'message':user, 'uploads':[uploaded]}))
            terminal=[d for e,d in suspended if e=="turn_end"];assert len(terminal)==1 and terminal[0]["status"]=="suspended", suspended
            record=confirmation_runtime.confirmation_service(loop).checkpoint(loop.session_id)
            if object_choice:
                assert record.resolution_action=='record_confirmation_answer'
                assert record.source=='host_upload_object_binding.v1' and record.spec_version=='upload_object_binding.v1'
                assert record.resolution_params['confirmation_type']=='file_scope'
                assert all(len(json.loads(o.value))==1 for o in record.options)
                object_names={json.loads(o.value)[0]['dataset'] for o in record.options}
                assert object_names==({'M06-promo','m06_promo','other'} if ambiguous else {'M06-promo','m06_promo'})
                # Inspect persisted host originals here; the main model still sees all public candidates.
                from data_agent.session.workspace_metadata import workspace_metadata_datasets
                object_metadata=workspace_metadata_datasets(json.loads((cfg.sessions_resolved/loop.session_id/'workspace_meta.json').read_text(encoding='utf-8')))
                object_ids={name:loop.context.workspace._publication_data_identity(name) for name in object_names}
                assert {name:object_metadata[name]['data_identity'] for name in object_names}==object_ids
                assert object_ids['M06-promo']==object_ids['m06_promo']
                if ambiguous:assert object_ids['other']!=object_ids['m06_promo']
                object_paths={name:object_metadata[name]['source_path'] for name in object_names}
                assert object_paths['M06-promo'] and object_paths['M06-promo']==object_paths['m06_promo']
                if ambiguous:assert object_paths['other'] and object_paths['other']!=object_paths['m06_promo']
                assert all(json.loads(o.value)[0]['upload_id']==uploaded['upload_id']
                    and json.loads(o.value)[0]['relation']=='replace' for o in record.options)
                assert not loop.context.analysis_state.answer_requirements[-1].get("source_data_identities",{}).get("other")
                assert loop.context.workspace.get_data_identity("m06_promo")["version_id"]==previous.data_version
                assert not model.audit_requests
                if restart:
                    from data_agent.web.agent_manager import AgentManager
                    manager=AgentManager(client_factory=lambda **kw:object(),auxiliary_client_factory=object)
                    loop=manager.get_or_create(session_id=loop.session_id)
                    app.config["agent_manager"]=manager
                    model=new_model();models.append(model)
                loop.client=model;loop.auxiliary_llm_client=model
                choice=next(o.value for o in record.options if json.loads(o.value)[0]['dataset']=='m06_promo')
                mapped=events(client.post("/api/chat/resume",json={"session_id":loop.session_id,"confirmation_id":record.confirmation_id,"user_response":choice,"expected_version":record.version,"idempotency_key":"object_choice"}))
                terminal=[d for e,d in mapped if e=="turn_end"];assert len(terminal)==1 and terminal[0]["status"]=="suspended",mapped
                resolved=confirmation_runtime.confirmation_service(loop).get(loop.session_id,record.confirmation_id)
                assert resolved.response==choice and resolved.response_id=='object_choice'
                assert model.object_selection==json.loads(choice)
                if restart:
                    assert model.object_proposal is None
                record=confirmation_runtime.confirmation_service(loop).checkpoint(loop.session_id)
                assert record.resolution_action=="record_confirmation_answer"
                assert record.confirmation_id!=resolved.confirmation_id
            assert record.resolution_params["measurement_mapping"]["dataset"]=="m06_promo"
            assert not any(r['id'] not in before_receipts and r['tool_name']=='transform_data'
                for r in loop.context.analysis_state.tool_receipts)
            if previous:assert record.data_version!=previous.data_version and record.confirmation_id!=previous.confirmation_id
            previous=record
            chosen=next(o for o in record.options if o.value!="unconfirmed" and len(json.loads(o.value)["cost_columns"])==2)
            # The card suspended this batch before the transform. Resume that same calculation.
            model.actions = [actions[-1]]
            loop.client=model;loop.auxiliary_llm_client=model
            resumed=events(client.post("/api/chat/resume",json={"session_id":loop.session_id,"confirmation_id":record.confirmation_id,"user_response":chosen.value,"expected_version":record.version,"idempotency_key":"version_"+str(index)}))
            terminal=[d for e,d in resumed if e=="turn_end"];assert len(terminal)==1 and terminal[0]["status"]=="completed",resumed
            answer=read_answer(loop.session_id,load_session(loop.session_id)["messages"][-1]["answer_ref"])
            facts=[c for c in answer["source_snapshot"]["claims"] if c.get("target",{}).get("statistic")=="accounting_net"]
            assert len(facts)==1 and facts[0]["value"]==str(expected)
            _assert_accounting_originals(loop,cfg,answer,dataset='m06_promo',net=expected,
                costs=['coupon_cost','channel_cost'],confirmation_id=record.confirmation_id,
                response_id='version_'+str(index),sums={'incremental_revenue':amount,'coupon_cost':14,'channel_cost':10})
            assert all("因果" in " ".join(c["limitations"]) for c in facts)
            assert answer["body"]==terminal[0]["reply_content"]
            assert answer['audit_status']=='reviewed' and all(r['status']=='answered' for r in answer['requirement_outcomes'])
            assert sum(len(m.audit_requests) for m in models)==1
            if previous_answer is not None:
                assert read_answer(loop.session_id,previous_reference)==previous_answer
            previous_answer=answer;previous_reference=load_session(loop.session_id)['messages'][-1]['answer_ref']
            if index == 0 and explicit and not wrong_ticket:
                original_source = record.resolution_params['measurement_mapping']['source_message_ref']
                reused = _AccountingModel('m06_promo', net=86, costs=['coupon_cost','channel_cost'],
                    mapping_source=original_source,
                    actions=[('tool_search', {'keyword': 'transform_data'})]
                            + _accounting_actions('m06_promo', continuation=True))
                reused.review_originals.update(original[2:5])
                reused.coalesce_tools = {'continue_analysis', 'transform_data'}
                reused.batch_actions = True
                loop.client = loop.auxiliary_llm_client = reused
                continuation = events(client.post('/api/chat', json={'session_id': loop.session_id,
                                                                    'message': original[3]}))
                assert [d['status'] for e, d in continuation if e == 'turn_end'] == ['completed'], continuation
                assert not [d for e, d in continuation if e == 'suspended']
                saved = load_session(loop.session_id)['messages'][-1]
                reused_answer = read_answer(loop.session_id, saved['answer_ref'])
                _assert_accounting_originals(loop, cfg, reused_answer, dataset='m06_promo', net=86,
                    costs=['coupon_cost','channel_cost'], confirmation_id=record.confirmation_id,
                    response_id='version_0', sums={'incremental_revenue':110,'coupon_cost':14,'channel_cost':10})
                assert reused_answer['audit_status']=='reviewed' and all(r['status']=='answered' for r in reused_answer['requirement_outcomes'])


def test_unfinished_original_target_cannot_silently_bind_new_version(engine, monkeypatch):
    import pandas as pd
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.request_requirements import business_input_current
    from data_agent.session.history import load_session
    loop, _ = engine
    first = '计算均值并解释限制'
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))

    class MissingExplanation(_NativeProductModel):

        def observe_host_review(self, request):
            super().observe_host_review(request)
            part, = [p for p in request['parts'] if p.get('request_root')]
            assert part['text'] == first
            refs = [c['id'] for c in request['claims'] if c['id'] in part['support_refs'] and c['target'].get('tool') == 'describe_dataset' and (c['target'].get('dataset') == 'orders') and (c['target'].get('statistic') == 'mean') and (c['target'].get('metric') == 'amount') and (c['value'] == 15)]
            assert len(refs) == 1
            self.original_mean_ref = refs[0]

        def review_live(self, view):
            response = super().review_live(view)
            doc = json.loads(response.text)
            for slot, part in view['parts'].items():
                if part['kind'] == 'request':
                    doc['decisions'][slot] = {'disposition': 'gap', 'reason': 'The original mean is computed; the requested interpretation is still absent.'}
            response.text = json.dumps(doc, ensure_ascii=False)
            return response
    loop.client = MissingExplanation('', 'orders', 'describe_dataset', {'name': 'orders', 'record_count': False, 'sum_columns': ['amount']}, [], [('start_analysis', {'datasets': ['orders']})], batch_actions=True, product_filters=[{'kind': 'claim', 'tool': 'describe_dataset', 'dataset': 'orders', 'statistic': 'mean', 'metric': 'amount'}])
    loop.auxiliary_llm_client = loop.client
    observed_turn(loop, first)
    original = read_answer(loop.session_id, load_session(loop.session_id)['messages'][-1]['answer_ref'])
    assert len(loop.client.host_review_requests) == 1 and loop.client.original_mean_ref
    old_req = loop.context.analysis_state.answer_requirements[0]
    assert old_req['source_data_identities']['orders'] == loop.context.workspace._publication_data_identity('orders')
    original_binding = deepcopy(old_req['source_data_identities'])
    assert next((o['status'] for o in original['requirement_outcomes'] if o['requirement_id'] == old_req['id'])) == 'partial'
    loop.prepare_for_bound_upload()
    external_source_write(loop, 'orders', pd.DataFrame({'amount': [999]}))
    current = '计算新版记录数'
    loop.client = _NativeProductModel('', 'orders', 'describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': []}, [], [('start_analysis', {'datasets': ['orders']})], batch_actions=True, product_filters=[{'kind': 'claim', 'tool': 'describe_dataset', 'dataset': 'orders', 'statistic': 'rows'}])
    loop.auxiliary_llm_client = loop.client
    declare_review_original(loop, original=current)
    loop.run_turn_structured(current)
    latest = read_answer(loop.session_id, load_session(loop.session_id)['messages'][-1]['answer_ref'])
    retained = next((r for r in loop.context.analysis_state.answer_requirements if r['id'] == old_req['id']))
    assert retained['source_data_identities'] == original_binding
    assert retained['lifecycle_status'] == 'active' and retained['original_text'] == first
    assert all((o['status'] != 'answered' for o in latest['requirement_outcomes'] if o['requirement_id'] == old_req['id']))
    assert not business_input_current(loop.context.analysis_state, retained, 'orders', loop.context.workspace._publication_data_identity('orders'))
    assert old_req['id'] not in {r['id'] for r in latest['source_snapshot']['requirements']}
    selected = {t['ref'] for t in latest['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted'}
    assert [c['value'] for c in latest['source_snapshot']['claims'] if c['id'] in selected] == [1]
    reference = next((m['answer_ref'] for m in load_session(loop.session_id)['messages'] if m.get('answer_id') == original['answer_id']))
    stored_original = read_answer(loop.session_id, reference)
    assert stored_original == original
    assert next((o['status'] for o in stored_original['requirement_outcomes'] if o['requirement_id'] == old_req['id'])) == 'partial'


@pytest.mark.parametrize('restart', [False, True])
def test_all_material_mappings_are_confirmed_serially_before_computation(engine, monkeypatch, restart):
    import pandas as pd
    from data_agent.agent.confirmation.models import SuspendedForConfirmation
    from data_agent.web.agent_manager import AgentManager
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    loop, _ = engine
    persist_original_data(loop, 'orders', pd.DataFrame({'amount': [10, 20], 'count': [1, 2]}))
    user = '先确认金额与次数的尺度，再报告各自均值'
    from tests.support.publication_runtime import _NativeProductModel
    mappings = [{'exact_span': span, 'dataset': 'orders', 'column': column} for span, column in [('金额', 'amount'), ('次数', 'count')]]
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    client = AppClient(loop)
    client.native = _NativeProductModel(user, 'orders', 'describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['amount', 'count']}, [], [('start_analysis', {'datasets': ['orders']}), *[('ask_user_question', {'measurement_mapping': mapping}) for mapping in mappings]])
    client.native.coalesce_tools = {'start_analysis', 'ask_user_question', 'describe_dataset'}
    loop.client = client
    loop.auxiliary_llm_client = client
    declare_review_original(loop, original=user)
    first = loop.run_turn_structured(user)
    assert isinstance(first, SuspendedForConfirmation)
    assert [r['tool_name'] for r in loop.context.analysis_state.tool_receipts] == ['start_analysis']
    record = confirmation_runtime.confirmation_service(loop).checkpoint(loop.session_id)
    assert record.resolution_params['measurement_mapping']['column'] == 'amount'
    assert 'publication_context' not in record.resolution_params
    if restart:
        manager = AgentManager(client_factory=lambda **kw: object(), auxiliary_client_factory=object)
        loop = manager.get_or_create(session_id=loop.session_id)
        loop.client = client
        loop.auxiliary_llm_client = client
    client.native.actions = [('ask_user_question', {'measurement_mapping': mappings[1]}), ('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['amount', 'count']})]
    second = loop.resume_turn(record.confirmation_id, 'raw', expected_version=record.version, idempotency_key='first_mapping')
    assert isinstance(second, SuspendedForConfirmation)
    assert [r['tool_name'] for r in loop.context.analysis_state.tool_receipts] == ['start_analysis']
    record = confirmation_runtime.confirmation_service(loop).checkpoint(loop.session_id)
    assert record.resolution_params['measurement_mapping']['column'] == 'count'
    client.native.actions = [('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['amount', 'count']})]
    final = loop.resume_turn(record.confirmation_id, 'raw', expected_version=record.version, idempotency_key='second_mapping')
    answer = read_answer(loop.session_id, load_session(loop.session_id)['messages'][-1]['answer_ref'])
    assert final.content == answer['body'] and all((r['status'] == 'answered' for r in answer['requirement_outcomes']))
    assert len(answer['source_snapshot']['confirmation_refs']) == 2
    assert len([r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'describe_dataset']) == 1
    accepted = {t['ref'] for t in answer['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted'}
    assert sorted((c['value'] for c in answer['source_snapshot']['claims'] if c['id'] in accepted and c.get('target', {}).get('statistic') == 'mean')) == [1.5, 15.0]
    assert len([r for r in answer['source_snapshot']['requirements'] if r.get('request_root') and r['text'] == user]) == 1


@pytest.mark.parametrize("streaming",[False,True])
def test_host_refresh_precedes_issued_snapshot_and_cannot_invalidate_unchanged_draft(engine,monkeypatch,streaming):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    loop,_=engine;user="报告当前记录数"
    calls=[]
    actual_prompt=loop._get_system_prompt
    def refresh():
        # Rebuild the same snapshot before the real prompt owner refreshes
        # scope and issues its view. No removed semantic-preparation hook.
        loop._publication_runtime=None
        system=actual_prompt()
        view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
        source=view['request_source']
        from data_agent.agent.request_context import answer_request_text
        calls.append(answer_request_text(view, loop._provider_messages()))
        assert loop._publication_runtime is not None
        return system
    monkeypatch.setattr(loop,"_get_system_prompt",refresh)
    issued=[]
    class FrozenInputClient(AppClient):
        def chat(self,messages,**kw):
            response=super().chat(messages,**kw)
            if any(c.name=='submit_answer' for c in response.tool_calls):
                view=json.loads(kw['system'].split('</accepted_answer_contract>\n',1)[1])
                assert 'snapshot_digest' not in view
                issued.append(view['request_source'])
            return response
    loop.client=FrozenInputClient(loop,"describe_dataset",{"name":"orders"})
    loop.auxiliary_llm_client=loop.client
    if streaming:
        events=observed_events(loop,'stream_turn',user);assert not [e for e in events if e["type"]=="error"]
        body="".join(e["text"] for e in events if e["type"]=="text_delta")
    else:
        declare_review_original(loop,original=user)
        body=loop.run_turn_structured(user).content
    answer=read_answer(loop.session_id,load_session(loop.session_id)["messages"][-1]["answer_ref"])
    assert answer['body']==body
    root=next(r for r in answer['source_snapshot']['requirements'] if r.get('request_root'))
    from data_agent.agent.request_context import request_source_view
    canonical=request_source_view(loop)
    assert root['source_turn']==canonical['request_id'] and root['text']==user
    assert issued[-1]['message_ref']==canonical['message_ref']
    assert not any(i["code"]=="stale_draft" for i in answer["issues"])
    assert len(issued)==1 and len(calls)>=2 and set(calls)=={user}


@pytest.mark.parametrize('initial', ['missing', 'partial', 'partial_changed'])
def test_actual_tool_load_reuses_one_intent_and_original_requirement(engine, monkeypatch, tmp_path, initial):
    from data_agent.llm.client import Response, ToolCall
    loop, cfg = engine
    user = '加载输入后报告记录数' if initial == 'missing' else '分别报告已有orders与加载loaded的记录数'
    datasets = ['loaded'] if initial == 'missing' else ['orders', 'loaded']
    prior_identity = loop.context.workspace.get_data_identity('orders')
    source = tmp_path / 'load-once.csv'
    source.write_text('amount\n1\n2\n', encoding='utf-8')
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer

    class LoadingClient(_NativeProductModel):
        changed = False

        def chat(self, messages, system='', **kw):
            response = super().chat(messages, system=system, **kw)
            if initial == 'partial_changed' and (not self.changed) and any((c.name == 'load_data' for c in response.tool_calls)):
                import pandas as pd
                self.changed = True
                external_source_write(loop, 'orders', pd.DataFrame({'amount': [999]}))
            return response

        def review_live(self, view):
            response = super().review_live(view)
            if self.changed:
                rows = {c['target']['dataset']: c['value'] for c in view['claims']
                        if c['target'].get('statistic') == 'rows'}
                assert rows == {'loaded': 2}
                document = json.loads(response.text)
                for slot, part in view['parts'].items():
                    if part['kind'] == 'request':
                        document['decisions'][slot] = {'disposition':'gap',
                            'reason':'只取得 loaded 的两行。orders 在本次执行期间换版，行数尚未核实。'}
                response.text = json.dumps(document, ensure_ascii=False)
            return response
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    from data_agent.agent.request_context import stage_local_sources
    stage_local_sources(loop, [str(source)])
    actions = [('load_data', {'source': str(source), 'name': 'loaded'}), ('start_analysis', {'datasets': datasets})]
    actions.extend((('describe_dataset', {'name': name, 'record_count': True}) for name in datasets))
    client = LoadingClient(user, None, None, None, [], actions, expected_root_kind='result', terminal_content=[])
    loop.client = client
    loop.auxiliary_llm_client = client
    declare_review_original(loop, original=user)
    result = loop.run_turn_structured(user)
    roots = [r for r in loop.context.analysis_state.answer_requirements if r.get('request_root')]
    assert len(roots) == 1 and roots[0]['original_text'] == user
    if initial == 'partial_changed':
        from data_agent.session.workspace import Workspace
        cold = Workspace()
        assert client.changed and cold.restore_persisted_snapshot(loop.session_id, 'orders')
        assert cold.get('orders')['amount'].tolist() == [999]
        assert cold.get_data_identity('orders') != prior_identity
        actual = loop.context.analysis_state.tool_receipts
        assert [r['arguments']['name'] for r in actual if r['tool_name']=='load_data'] == ['loaded']
        assert [r['arguments']['name'] for r in actual if r['tool_name']=='describe_dataset'] == ['loaded']
        saved = read_answer(loop.session_id, load_session(loop.session_id)['messages'][-1]['answer_ref'])
        assert result.content == saved['body'] and saved['requirement_outcomes'][0]['status'] == 'partial'
        visible = {row['ref'] for row in saved['render_trace'] if row['kind']=='claim' and row['disposition']=='accepted'}
        assert [(c['target']['dataset'], c['value']) for c in saved['source_snapshot']['claims']
                if c['id'] in visible and c['target'].get('statistic')=='rows'] == [('loaded', 2)]
        return
    answer = read_answer(loop.session_id, load_session(loop.session_id)['messages'][-1]['answer_ref'])
    assert result.content == answer['body'] and all((o['status'] == 'answered' for o in answer['requirement_outcomes']))
    identities = roots[0]['source_data_identities']
    assert set(identities) == set(datasets)
    if initial == 'partial':
        assert identities['orders'] == prior_identity
    assert identities['loaded'] == loop.context.workspace._publication_data_identity('loaded')
    selected = {t['ref'] for t in answer['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted'}
    assert sorted((c['value'] for c in answer['source_snapshot']['claims'] if c['id'] in selected and c.get('target', {}).get('statistic') == 'rows')) == ([2] if initial == 'missing' else [2, 12])


def test_ambiguous_selected_objects_preserve_original_demand_without_formula_authority(engine,monkeypatch):
    import io
    import pandas as pd
    from data_agent.agent.confirmation.models import SuspendedForConfirmation
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from data_agent.web.app import create_app
    from data_agent.session.run_state import RunStates
    from tests.support.publication_inputs import load_original_input
    loop,cfg=engine
    text="分别替换两个对象并计算账面净收益"
    source_dir=cfg.workspace_resolved/'object-originals';source_dir.mkdir(parents=True,exist_ok=True)
    originals_data={'orders':loop.context.workspace.get('orders').copy(),
        'second':pd.DataFrame({'amount':[30], 'coupon':[2], 'channel':[1]})}
    for name,data in originals_data.items():
        path=source_dir/(name+'.csv');data.to_csv(path,index=False)
        receipt, loaded = load_original_input(loop,path,name,action='reload_data' if name=='orders' else 'load_data')
        assert receipt and loaded['dataset'] == name, loaded
        expected = pd.read_csv(path, parse_dates=['day'] if 'day' in data else None)
        pd.testing.assert_frame_equal(loop.context.workspace.get(name),expected,check_dtype=False,check_exact=True)
    preparation = deepcopy(loop.context.analysis_state.tool_receipts)
    originals={name:deepcopy(loop.context.workspace._publication_data_identity(name)) for name in ['orders','second']}
    app=create_app();app.config['agent_manager']=SimpleNamespace(get_or_create=lambda **kw:loop,get=lambda sid:loop,runs=RunStates())
    with app.test_client() as http:
        uploads=[http.post('/api/upload',data={'file':(io.BytesIO(b'amount,coupon,channel\n100,2,1\n'),name)},
            content_type='multipart/form-data').get_json() for name in ['first-replacement.csv','second-replacement.csv']]
        selected=[{'upload_id':upload['upload_id'],'dataset':name,'relation':'replace'}
            for upload,name in zip(uploads,['orders','second'])]
        model=_UploadObjectsOnlyModel('',None,None,None,[],[],
            expected_root_kind='result',expected_result_available=False,
            
            terminal_content=[{'purpose':'limitation',
                'text':'仅收到对象选择，尚未完成换源或确认任何净收益公式；不能计算账面净收益。'}])
        loop.client=model;loop.auxiliary_llm_client=model
        response=http.post('/api/chat',json={'session_id':loop.session_id,'message':text,'uploads':uploads})
        assert response.status_code==200
        ends=[json.loads(block.split('\ndata: ',1)[1]) for block in response.get_data(as_text=True).split('\n\n')
            if block.startswith('event: turn_end\n')]
        assert len(ends)==1 and ends[0]['status']=='suspended'
    record=confirmation_runtime.confirmation_service(loop).checkpoint(loop.session_id)
    assert record.resolution_action=='record_confirmation_answer'
    assert record.source=='host_upload_object_binding.v1' and record.spec_version=='upload_object_binding.v1'
    assert len(record.options)==2
    proposal=next(o.value for o in record.options if json.loads(o.value)==selected)
    assert not model.audit_requests and loop.context.analysis_state.tool_receipts == preparation
    final=loop.resume_turn(record.confirmation_id,proposal,expected_version=record.version,idempotency_key='objects-only')
    assert not isinstance(final,SuspendedForConfirmation)
    resolved=confirmation_runtime.confirmation_service(loop).get(loop.session_id,record.confirmation_id)
    assert resolved.response==proposal and resolved.response_id=='objects-only'
    assert model.object_selection==selected
    answer=read_answer(loop.session_id,load_session(loop.session_id)['messages'][-1]['answer_ref'])
    root, = [r for r in loop.context.analysis_state.answer_requirements if r.get('request_root') and r['original_text']==text]
    assert root['original_text']==text and not root.get('necessary_deliveries') and 'selector' not in root
    assert not root.get('business_requirement_id') and not root.get('source_data_identities')
    assert {name:loop.context.workspace._publication_data_identity(name) for name in originals}==originals
    assert final.content==answer['body'] and answer['requirement_outcomes'][0]['status']!='answered'
    assert not answer['source_snapshot']['claims'] and loop.context.analysis_state.tool_receipts == preparation


def test_original_b07_table_formula_and_chart_share_one_review_and_reply(engine):
    from scripts.testing.run_p7_browser_rehearsal import _write_fixtures
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from data_agent.llm.client import Response
    from data_agent.tools.registry import registry
    from tests.support.publication_runtime import expand_answer_references
    loop,cfg=engine
    cfg.workspace_resolved.joinpath('inbox').mkdir(parents=True,exist_ok=True)
    _write_fixtures(cfg.workspace_resolved.parent)
    original='【CONTENT-B07】展示表格与公式和图表，保留当前原值与范围。'
    expected_display = '## 当前数据概览\n\n| 指标 | 数值 | 口径 |\n|---|---:|---|\n| 订单金额 | 120 | 当前导入的 12 条订单 |\n| 订单数 | 12 | 当前导入记录数 |\n\n计算关系为：$$\\text{平均订单金额}=\\frac{120}{12}=10$$\n\n该结果只描述当前导入的 12 条记录，不能外推总体。'
    class PresentationClient(_NativeProductModel):
        review_count=0
        def chat(self,messages,system='',tools=None,**kwargs):
            if '</accepted_answer_contract>\n' in system and not self.actions:
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                refs=expand_answer_references(view)
                def quantity(statistic,value):
                    products={row['ref'] for row in model_product_slots(view).values()
                        if row['kind']=='claim' and row['target'].get('tool')=='describe_dataset'
                        and row['target'].get('statistic')==statistic and row['target'].get('dataset')=='presentation_sales'}
                    options=[slot for slot,row in refs.items() if row['kind']=='quantity'
                        and row.get('claim_id') in products and row.get('path')==[]]
                    assert len(options)==1 and refs[options[0]]['value']==value,(statistic,value,refs)
                    return {'ref':options[0],'decimals':0}
                amount,rows,average=quantity('sum',120),quantity('rows',12),quantity('mean',10)
                runs=[{'text':'## 当前数据概览\n\n| 指标 | 数值 | 口径 |\n|---|---:|---|\n| 订单金额 | '},amount,
                    {'text':' | 当前导入的 '},rows,{'text':' 条订单 |\n| 订单数 | '},rows,
                    {'text':' | 当前导入记录数 |\n\n计算关系为：$$\\text{平均订单金额}=\\frac{'},amount,
                    {'text':'}{'},rows,{'text':'}='},average,{'text':'$$\n\n该结果只描述当前导入的 '},rows,
                    {'text':' 条记录，不能外推总体。'}]
                from tests.support.publication_runtime import public_product_slots
                from tests.support.markdown_emitter import markdown_from_typed
                return Response(text=markdown_from_typed({
                    'content': [{'purpose': 'interpretation', 'runs': runs}],
                    'products': public_product_slots(view, [
                        {'kind': 'claim', 'tool': 'run_python'},
                        {'kind': 'artifact', 'tool': 'create_chart'},
                    ]),
                }))
            return super().chat(messages,system=system,tools=tools,**kwargs)
        def observe_host_review(self,request):
            super().observe_host_review(request);self.review_count+=1
            root,=[p for p in request['parts'] if p.get('request_root')]
            assert root['text']==original
            native=[c for c in request['claims'] if c['id'] in root['support_refs']
                and c['target'].get('tool')=='describe_dataset'
                and (c['target'].get('statistic'),c['target'].get('metric'),c['value']) in
                    {('sum','amount',120),('rows',None,12),('mean','amount',10)}]
            assert len(native)==3
            text_parts = [p['text'] for p in request['parts'] if p.get('kind') == 'text']
            reviewed = " ".join(" ".join(text_parts).split())
            normalized = reviewed.replace(r"\frac{120}{12}=10.0$$", r"\frac{120}{12}=10$$")
            assert normalized == " ".join(expected_display.split()), reviewed
            self.review_texts.update(text_parts)
            assert len([a for a in request['answer_context']['artifacts'] if a['id'] in root['support_refs']])==1
    code="df=get_dataset('presentation_sales')\nresult={'amount_sum':float(df['amount'].sum()),'records':len(df),'average_amount':float(df['amount'].mean())}\nresult"
    client=PresentationClient(original,None,None,None,[],[
        ('start_analysis',{'datasets':['presentation_sales']}),
        ('create_chart',{'chart_type':'bar','data':'presentation_sales','title':'日期金额原值','x_col':'date','y_col':'amount','purpose':'evidence','scale_mode':'raw','evidence_ids':'presentation_source_original'}),
        ('run_python',{'code':code,'inputs':['presentation_sales'],'outputs':[{'key':key,'kind':'measurement'} for key in ['amount_sum','records','average_amount']]}),
        ('describe_dataset',{'name':'presentation_sales','record_count':True,'sum_columns':['amount']})],expected_root_kind='result',
        )
    client.review_execution_data.update(map(encode, [
        {"amount_sum": 120.0}, {"records": 12}, {"average_amount": 10.0},
        {"presentation_sales": {"fields": ["order_id", "date", "channel", "amount"]}},
        {"presentation_sales": {"rows": 12}}, {"presentation_sales": {"row_scopes": []}},
    ]))
    _,loaded=execute(loop,'load_data',{'source':'F-SALES.csv','name':'presentation_sales'})
    assert not loaded.get('error')
    _,preview=execute(loop,'preview_data',{'name':'presentation_sales','n':12})
    assert preview['observation']['returned_rows']==12
    loop.messages.append({'role':'user','request_id':'msg_presentation_source_preparation',
        'content':'记录已提供原表的完整预览作为随后原值制图的来源，不升级业务结论。'})
    loop._auto_save()
    _,evidence=execute(loop,'record_evidence_record',{'record_json':{
        'id':'presentation_source_original','claim':'当前原表的日期与金额记录',
        'dataset':'presentation_sales','method':'preview_data','tool_calls':['preview_data'],
        'result_summary':'完整原表记录，供原值制图','limitations':['仅描述当前原表，不外推总体。'],'confidence':'medium'}})
    assert not evidence.get('error')
    loop.client=loop.auxiliary_llm_client=client
    events=observed_events(loop,'stream_turn',original)
    assert not [e for e in events if e['type'] in {'error','suspended'}],events
    answer=read_answer(loop.session_id,load_session(loop.session_id)["messages"][-1]["answer_ref"])
    claims=answer["source_snapshot"]["claims"]
    expected={'amount_sum':120.,'records':12,'average_amount':10.}
    program={c['basis_refs'][0]['result_path'][-1]:c for c in claims if c['target'].get('tool')=='run_python'}
    assert {key:c['value'] for key,c in program.items()}==expected
    receipts=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='run_python']
    assert len(receipts)==1
    receipt=receipts[0]
    import hashlib
    raw=(cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path']).read_bytes()
    assert 'sha256:'+hashlib.sha256(raw).hexdigest()==receipt['detail_ref']['sha256']
    result=json.loads(raw)
    assert result['result_data']==expected and result['outputs']==[{'key':key,'kind':'measurement'} for key in expected]
    selected={t['ref'] for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
    for key,claim in program.items():
        proof=claim['basis_refs'][0]
        assert claim['id'] in selected, [(p['presentation_position']['path'], p['text'])
            for request in client.audit_requests for p in request['parts'].values()
            if p.get('presentation_position', {}).get('readonly')]
        assert proof['receipt_id'] == receipt['id'] and proof['tool_name'] == 'run_python'
        assert proof['session_id']==loop.session_id and proof['result_path']==['result_data',key]
        assert set(proof['data_identities'])=={'presentation_sales'}
        assert result[proof['result_path'][0]][proof['result_path'][1]]==claim['value']==expected[key]
        assert claim['target']['completion_gap']['status']=='evidence_insufficient'
    from data_agent.agent.publication.products import collect_products
    replayed,_,_,_,_=collect_products(loop.context.analysis_state,loop.session_id)
    assert {c['id']:c for c in replayed if c['id'] in {p['id'] for p in program.values()}}=={p['id']:p for p in program.values()}
    assert all(o["status"]=="answered" for o in answer["requirement_outcomes"])
    assert len(answer["artifact_refs"])==1 and answer["artifact_refs"][0]["type"]=="chart"
    assert "| 订单金额 | 120 |" in answer["body"] and "不能外推总体" in answer["body"]
    assert '\\frac{120}{12}=10' in answer['body'] and client.review_count==1
    assert answer["audit_status"]=="reviewed" and answer["source_snapshot"]["mode"]=="analysis"

    # Bind this original date/amount chart's cosmetic theme to the actual producer
    # and HTML figure. These are reads of existing outputs, not extra tool calls.
    import re
    chart_ref=answer['artifact_refs'][0]
    chart_receipts=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='create_chart']
    assert len(chart_receipts)==1
    chart_receipt=chart_receipts[0]
    assert chart_ref['target']['receipt_id']==chart_receipt['id']
    expected_chart = {
        'chart_type':'bar','data':'presentation_sales','title':'日期金额原值',
        'x_col':'date','y_col':'amount','purpose':'evidence','scale_mode':'raw',
        'evidence_ids':'presentation_source_original'}
    assert chart_receipt['arguments'] == expected_chart
    assert chart_ref['target']['parameters'] == registry.get('create_chart').effective_arguments(expected_chart)
    source_identity=answer['source_snapshot']['data_identities']['presentation_sales']
    assert chart_ref['target']['data_identities']=={'presentation_sales':source_identity}
    session_root=(cfg.sessions_resolved/loop.session_id).resolve()
    chart_path=(session_root/chart_ref['path']).resolve()
    assert chart_path.is_relative_to(session_root/'charts')
    chart_raw=chart_path.read_bytes()
    assert 'sha256:'+hashlib.sha256(chart_raw).hexdigest()==chart_ref['sha256']
    chart_rows=[r for r in json.loads((session_root/'artifacts.json').read_text(encoding='utf-8'))
        if r.get('id')==chart_ref['id']]
    assert len(chart_rows)==1 and chart_rows[0]['sha256']==chart_ref['sha256']
    assert chart_rows[0]['path']=='sessions/'+loop.session_id+'/'+chart_ref['path']
    assert chart_rows[0]['type']=='chart' and chart_rows[0]['description']==chart_ref['description']=='日期金额原值'
    chart_metadata=json.loads(chart_path.with_suffix('.json').read_text(encoding='utf-8'))
    assert {key:chart_metadata[key] for key in ('title','chart_type','dataset','x_col','y_cols','aggregation','row_count')}=={
        'title':'日期金额原值','chart_type':'bar','dataset':'presentation_sales',
        'x_col':'date','y_cols':['amount'],'aggregation':'','row_count':12}
    assert all(chart_metadata['data_identity'][key]==value for key,value in source_identity.items())
    assert chart_metadata['figure']['layout']['title']['text']=='日期金额原值'
    chart_html=chart_raw.decode('utf-8')
    plot_calls=list(re.finditer(r'Plotly\.newPlot\(\s*"[^"]+"\s*,',chart_html))
    assert len(plot_calls)==1
    plot_tail=chart_html[plot_calls[0].end():].lstrip()
    html_data,offset=json.JSONDecoder().raw_decode(plot_tail)
    plot_tail=plot_tail[offset:].lstrip()
    assert plot_tail.startswith(',')
    html_layout,_=json.JSONDecoder().raw_decode(plot_tail[1:].lstrip())
    assert html_data==chart_metadata['figure']['data'] and html_layout==chart_metadata['figure']['layout']
    assert html_layout['title']['text']=='日期金额原值'
    assert len(html_data)==1 and html_data[0]['type']=='bar' and html_data[0]['name']=='amount'
    assert html_data[0]['x']==[f'2026-09-{day:02d}T00:00:00' for day in range(1,13)]
    chart_trace=[t for t in answer['render_trace'] if t['kind']=='artifact'
        and t['disposition']=='accepted' and t['ref']==chart_ref['id']]
    assert len(chart_trace)==1
    span = chart_trace[0]
    assert '日期金额原值' in answer['body'][span['start']:span['end']]
    assert '渠道金额对比' not in answer['body']
    from data_agent.web.reply_presentation import accepted_reply_presentation

    reply = load_session(loop.session_id)['messages'][-1]
    artifacts, placements = accepted_reply_presentation(reply, loop.session_id)
    assert [(record['id'], record['sha256']) for record in artifacts] == [(chart_ref['id'], chart_ref['sha256'])]
    assert placements == [{'artifact_id': chart_ref['id'], 'start': span['start'], 'end': span['end']}]


def test_knowledge_with_registered_data_example_uses_audit_for_actual_data(engine):
    from data_agent.agent.publication.snapshots import current_request_uses_data, snapshot_for_turn
    from data_agent.session.history import load_canonical_history
    from data_agent.agent.publication.contracts import ContractError
    loop,_=engine
    request(loop,"解释记录数的方法",kind="knowledge")
    state=loop.context.analysis_state;before=deepcopy(state.answer_requirements)
    author=_NativeProductModel('', 'orders', 'describe_dataset',
        {'name':'orders','record_count':True,'sum_columns':[]},[],
        terminal_content=[{'purpose':'knowledge','text':'当前记录数仅作方法示例，不代表其他样本或总体。'}],
        product_filters=[{'kind':'claim','dataset':'orders','statistic':'rows'}])
    loop.client=loop.auxiliary_llm_client=author
    observed_turn(loop,"以当前样本记录数举例")
    snap=snapshot_for_turn(loop)
    assert current_request_uses_data(loop) and snap.as_dict()["mode"]=="analysis"
    assert state.answer_requirements[-1]["source_data_identities"]=={"orders":loop.context.workspace.get_data_identity("orders")}


def test_recorded_m02_synthesis_scope_does_not_turn_unreadable_data_into_missing(engine):
    """Recompute captured inputs; old model answer/digest stays immutable."""
    from io import StringIO
    from pathlib import Path
    import pandas as pd
    from tests.support.publication_inputs import requirement_fixture, install_requirement_fixtures
    from data_agent.session.history import load_canonical_history, save_session
    trace=json.loads((Path(__file__).parent/"fixtures/p5-contract-reset-20261009.json").read_text(encoding="utf-8"))
    loop,_=engine
    persist_original_data(loop,"M02-retention",pd.read_csv(StringIO(trace["csv"])))
    loop.messages.append({"role":"user","content":trace["user_input"],"request_id":"recorded_m02"})
    save_session(loop.messages,loop.session_id)
    records=[requirement_fixture(loop.session_id,load_canonical_history(loop.session_id),'recorded_m02',
        trace['user_input'][x['source_start']:x['source_end']],source_start=x['source_start'],semantic_kind=x['semantic_kind'],
        business_scope={'datasets':['M02-retention'],'metrics':['retention']},attributes={'purposes':x['purposes']}) for x in trace['requirements']]
    ids=install_requirement_fixtures(loop.context.analysis_state,records)

    loop.context.turn_requirement_ids=ids
    loop._publication_turn_id="recorded_m02_local"
    from tests.support.plan_inputs import declare_goal_deliveries
    declare_goal_deliveries(loop,[(ids[0],"series",{"datasets":["M02-retention"],"metrics":["retention"]}),(ids[1],"scenario",{"datasets":["M02-retention"],"metrics":["retention"]})])
    execute(loop,"preview_data",{"name":"M02-retention","n":10})
    execute(loop,"curve_fitting",{"name":"M02-retention","x_col":"day","y_col":"retention","scenario_points":[10,14,21,30]})
    scope_before=loop.context.refresh_workspace_scope()
    assert scope_before.phase=='execution'
    snapshot=component_snapshot(loop).as_dict()
    assert snapshot["claims"] and "M02-retention" in snapshot["data_identities"]
    assert snapshot["requirements"][0]["gap"] is None
    assert loop.context.workspace._publication_dataset_exists("M02-retention") is True
    assert loop.context.workspace._publication_dataset_exists("missing") is False
    assert loop.context.workspace_scope==scope_before
