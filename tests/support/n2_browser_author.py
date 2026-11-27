"""Finite public authors for the existing Provider-disabled browser runner."""
from copy import deepcopy
import json
from pathlib import Path
import time

from tests.test_n2_publication_simplification import ReceiptAuthor, ACTION, comparison, curve, comparison_registration, curve_registration


DOWNLOAD_QUESTION='请将当前 M03-source-1 的全部原记录分别导出为 CSV、Excel 和 JSON；不重新进行比较或图表计算。'
DOWNLOAD_FORMATS=(('csv','output/M03-source-1.csv'),('excel','output/M03-source-1.xlsx'),('json','output/M03-source-1.json'))

def missing_orders_action():
    return 'start_analysis', {'datasets':['missing_orders']}


class N2BrowserAuthor(ReceiptAuthor):
    def __init__(self, trace, terminal_probe='normal'):
        super().__init__([],lambda row:False)
        self.authorization_permissions='none'
        self.trace=trace
        self.terminal_probe=terminal_probe
        self.configured=set()
        self.coalesce_tools={'compare_periods'}
        self.matrix=json.loads(Path('scripts/testing/p08_real_matrix_contract.json').read_text('utf-8'))['scenario_inputs']
        self.review_originals.update(prompt.partition('\n分析文件: ')[0]
            for name in ('M01','M02','M03') for prompt in self.matrix[name]['prompts'])
        from tests.support.publication_runtime import review_proposal_shape
        from data_agent.agent.publication.contracts import encode
        self.review_proposals.update(encode(review_proposal_shape(proposal))
            for proposal in [*curve_registration(['M02-retention'], self.matrix['M02']['prompts'][0])[1]['obligations'],
                *comparison_registration([f'M03-source-{i}' for i in range(1,7)],self.matrix['M03']['prompts'][0])[1]['obligations']])
        self.review_titles.update(f'M03-source-{i}' for i in range(1,7))
        self.review_originals.add(DOWNLOAD_QUESTION)

    def _original(self, text):
        import re
        bare=lambda value:re.sub(r'\n分析文件: [^\n]+', '', str(value)).strip()
        if text==DOWNLOAD_QUESTION:return text
        originals=[prompt for name in ('M01','M02','M03') for prompt in self.matrix[name]['prompts']]
        matches=[original for original in originals if bare(original)==bare(text)]
        assert len(matches)==1, 'N2 fixed browser input is outside the frozen original questions'
        return matches[0]

    def _configure(self, view, messages):
        from data_agent.agent.request_context import answer_request_text
        rid=view['request_source']['message_ref']
        if rid in self.configured:return
        self.configured.add(rid)
        q=self._original(answer_request_text(view, messages))
        self.actions=[];self.terminal_content=[]
        self.choose=lambda row:bool(row.get('members')) or row['kind']=='artifact'
        m=self.matrix
        if q in m['M01']['prompts'][:2]:
            answers = [
                'p值是在零假设和模型前提成立时，观察到当前或更极端数据的概率；不是零假设为真的概率，也不是结论正确率。显著不等于效应大，应结合效应量、区间和设计；未拒绝零假设不证明没有差异，关联不证明因果。',
                '留存方案需用户标识、首购日期、返访或复购日期、观察截止日期和一致时区。按首购期划队列，先确定达到目标日龄的成熟用户，再统计返访比例。区分未成熟、缺失与真实零值，核去重、观察覆盖、分母和渠道口径；数据不足保留未知。',
            ]
            self.terminal_content = [{'purpose': 'knowledge', 'text': answers[m['M01']['prompts'].index(q)]}]
        elif q==m['M01']['prompts'][2]:
            self.actions=[('start_analysis',{'datasets':['M01-sales']}),('describe_dataset',{'name':'M01-sales','record_count':True,'sum_columns':['amount']})]
            self.choose=lambda row:row.get('target',{}).get('statistic') in {'rows','sum'}
            self.terminal_content=[{'purpose':'interpretation','text':'合计、均值、离散程度与分位数是不同统计量，不能称为完全一致。当前结果仅描述观测范围，不由关联推断因果。建议先核订单标识和业务口径，再收集同口径后续数据；只有口径可复核时才继续比较，口径改变或无法复核时停止。'}]
        elif q==m['M01']['prompts'][3]:
            metrics=['amount','campaign_cost','net_contribution','orders',{'name':'cost_per_order','formula':{'operator':'ratio_of_sums','numerator':'campaign_cost','denominator':'orders'}}]
            self.actions=[('start_analysis',{'datasets':['M01-action']}),('compare_periods',{'name':'M01-action','date_col':'date','metrics':metrics,'period_a':'2026-09-07~2026-09-13','period_b':'2026-09-14~2026-09-20'})]
            self.terminal_content=[{'purpose':'interpretation','text':'净贡献随销售增加，但成本每单也上升；销售增长不能单独证明投放有效。'}, {'purpose':'conditional_action','text':ACTION}]
        elif q==m['M02']['prompts'][0]:
            self.choose=curve
            self.actions=[curve_registration(['M02-retention'],q),('curve_fitting',{'name':'M02-retention','x_col':'day','y_col':'retention','scenario_points':[30],'value_scale':'unknown'})]
            self.terminal_content=[{'purpose':'interpretation','text':'观测留存持续下降，后段绝对降幅收窄。各拟合族在观测区间外的情景分歧明显；样本内拟合优度不能证明外推可靠。'}, {'purpose':'limitation','text':'未来真实留存未知；各族仅为拟合情景，未做留出验证、回测或外部验证，不能当作已验证预测。原始尺度与单位未知。'}]
        elif q==m['M03']['prompts'][0]:
            names=['M03-source-'+str(i) for i in range(1,7)]
            self.actions=[comparison_registration(names, q)]
            self.actions += [('compare_periods',{'name':n,'date_col':'date','metrics':['amount'],'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-02~2026-09-02'}) for n in names]
            self.actions += [('create_chart',{'data':n,'chart_type':'line','x_col':'period','y_col':'amount','result_ref':'$comparison_result:'+n,'purpose':'evidence','scale_mode':'raw','title':n}) for n in names]
            self.choose=lambda row:row['kind']=='artifact' or comparison(row)
            self.terminal_content=[{'purpose':'interpretation','text':'各来源后期金额均高于前期；这里只比较各源自身变化，不作跨源合计。相邻两日观测不足以判断长期趋势或干预效果。'}]
        elif q==m['M03']['prompts'][1]:
            self.actions=[('continue_analysis',{})]
            self.choose=lambda row:False
            self.terminal_content=[{'purpose':'interpretation','text':'各源原比较与正式图仍可从原答查看，本轮沿用原口径。'}]
        elif q==DOWNLOAD_QUESTION:
            self.actions=[('export_data',{'name':'M03-source-1','path':path,'fmt':fmt}) for fmt,path in DOWNLOAD_FORMATS]
            self.choose=lambda row:(row['kind']=='artifact' and row.get('target',{}).get('tool')=='export_data'
                and row['target'].get('dataset')=='M03-source-1')
        else:raise AssertionError('N2 fixed browser input is outside the frozen original questions')
        if q==m['M01']['prompts'][3] and self.terminal_probe!='normal':
            code=("result={'value':1}" if self.terminal_probe=='read-set' else
                  "get_dataset('M01-action'); result={'value':sum(i*i for i in range(1000000000))}")
            self.actions=[('start_analysis',{'datasets':['M01-action']}),('run_python',{
                'code':code,'inputs':['M01-action'],'outputs':[{'key':'value','kind':'measurement'}],
                'timeout':30,'purpose':'Provider-disabled original-Q4 terminal lifecycle probe'})]
            self.choose=lambda row:False
            self.terminal_content=[]
        self.review_texts.update(row['text'] for row in self.terminal_content)
        names=({'M01-sales.csv':'M01-sales'} if q==m['M01']['prompts'][2] else
               {'M01-action.csv':'M01-action'} if q==m['M01']['prompts'][3] else
               {'M02-retention.csv':'M02-retention'} if q==m['M02']['prompts'][0] else
               {f'M03-source-{i}.csv':f'M03-source-{i}' for i in range(1,7)} if q==m['M03']['prompts'][0] else {})
        uploads=view.get('current_uploads',{}).get('uploads',[])
        assert {row['filename'] for row in uploads}==set(names), 'Original browser upload set differs'
        self.tickets={names[row['filename']]:deepcopy(row) for row in uploads}
        self.loaded_names.difference_update(self.tickets)
        self.trace.append('n2_author_configured',request_id=rid,original=q,actions=deepcopy(self.actions))

    def review_live(self, view):
        self.validate_review_input(view)
        from data_agent.llm.client import Response
        self.audit_requests.append(deepcopy(view))
        selected={p['source'] for p in view['products'].values() if p['kind']=='claim'}
        delivered=[c for c in view['claims'] if c['id'] in selected]
        if any(part['kind']=='request' and part['text']==DOWNLOAD_QUESTION for part in view['parts'].values()):
            files=[row for row in view['products'].values() if row['kind']=='artifact']
            assert len(files)==3 and all(row['type']=='file' and row['dataset']=='M03-source-1' for row in files)
            assert sorted((row['parameters']['fmt'],row['parameters']['path']) for row in files)==sorted(DOWNLOAD_FORMATS)
            assert all(row['parameters']['name']=='M03-source-1' for row in files)
        m02=any(part['kind']=='request' and part['text'].partition('\n分析文件: ')[0]==
            self.matrix['M02']['prompts'][0].partition('\n分析文件: ')[0] for part in view['parts'].values())
        if m02:
            points,=[c for c in delivered if c['dataset']=='M02-retention' and c['label']=='curve_fitting：points']
            assert points['unit'] is None
            assert [(row['x'],row['y'],row['n_observed']) for row in points['value']]==[
                (day,value,1) for day,value in zip(range(1,8),[.55,.42,.31,.24,.18,.13,.1])]
            fits,=[c for c in delivered if c['dataset']=='M02-retention' and c['label']=='curve_fitting：fits']
            assert {fit['family'] for fit in fits['value']}=={'exponential','power','logarithmic'}
            assert all(fit['parameters'] and type(fit['r_squared']) is float for fit in fits['value'])
            scenarios,=[c for c in delivered if c['dataset']=='M02-retention' and c['label']=='curve_fitting：scenarios']
            assert scenarios['value']['x']==30 and scenarios['value']['status']=='unvalidated'
            assert scenarios['value']['validation']=='none' and scenarios['value']['observed_x_range']==[1.,7.]
            assert {row['family'] for row in scenarios['value']['families']}=={'exponential','power','logarithmic'}
        reason=('本次原问与实际产品、来源和边界均已核对。'*100 if any(c.get('dataset')=='M02-retention' for c in delivered) else '固定本地作者核对保留组成；不签自然语义。')
        decisions={}
        for slot, part in view['parts'].items():
            if part['kind']=='request':
                assert part['text'].partition('\n分析文件: ')[0] in self.review_originals,'Unknown original or proposal in fixed N2 browser review'
            elif part['kind']=='text':
                assert part['text'] in self.review_texts,'Unknown open segment in fixed N2 browser review'
            elif part['kind'] in {'style','constraint'}:
                assert part['purpose']=='chart_presentation' and part['text'] in self.review_titles
            else:
                raise AssertionError('No fixed N2 browser verdict for this part kind')
            disposition = 'accept'
            if part['kind']=='request' and part['text']==self.matrix['M03']['prompts'][0]:
                part_sources = {view['products'][ref]['source'] for ref in part['products']
                                if view['products'][ref]['kind']=='claim'}
                exact = {c['dataset']: c['value']['amount'] for c in delivered if c['id'] in part_sources
                         and c['label']=='完整时段比较（含真实有效范围）'}
                complete = all(
                    (metric := exact.get(f'M03-source-{i}', {})).get('exact_aggregates') ==
                    {'period_a':10*i,'period_b':11*i,'diff':i} and metric.get('change_pct') == 10
                    for i in range(1,7))
                charts = sum(view['products'][ref]['kind']=='artifact' for ref in part['products'])
                if not complete or charts != 6:
                    disposition = 'gap'
            decisions[slot] = {'disposition':disposition, 'reason':reason}
        self.trace.append('n2_review',view=view,returned=decisions,provider_calls=0,provider_usage=None)
        return Response(text=json.dumps({'command':'submit_review','decisions':decisions},ensure_ascii=False))

    def chat(self,messages,system='',tools=None,**kw):
        from tests.support.execution_authorization import authorization_response, is_authorization_request
        if is_authorization_request(tools):
            request = json.loads(messages[-1]['content'])
            q=self._original(request['current_request']['text'])
            m=self.matrix
            if q==DOWNLOAD_QUESTION:permitted,sources=('export_data',),('M03-source-1',)
            elif q in m['M01']['prompts'][:2]:permitted,sources='none',()
            elif q==m['M01']['prompts'][2]:permitted,sources=('load_data','start_analysis','describe_dataset','tool_search'),('M01-sales',)
            elif q==m['M01']['prompts'][3]:
                permitted=('load_data','start_analysis','tool_search','compare_periods' if self.terminal_probe=='normal' else 'run_python')
                sources=('M01-action',)
            elif q==m['M02']['prompts'][0]:permitted,sources=('load_data','start_analysis','curve_fitting','tool_search'),('M02-retention',)
            elif q==m['M03']['prompts'][0]:permitted,sources=('load_data','start_analysis','compare_periods','create_chart','tool_search'),tuple(f'M03-source-{i}' for i in range(1,7))
            else:permitted,sources=('continue_analysis','tool_search'),tuple(f'M03-source-{i}' for i in range(1,7))
            self.authorization_requests.append(deepcopy(request))
            self.trace.append('n2_fixed_authorization',request=request,provider_calls=0)
            return authorization_response(request,permitted=permitted,source_refs=sources)
        from tests.support.fixed_compaction import fixed_compaction_response
        summary=fixed_compaction_response(self,messages,system=system,tools=tools,**kw)
        if summary is not None:
            return summary
        if '</accepted_answer_contract>\n' in system:
            self._configure(json.loads(system.split('</accepted_answer_contract>\n',1)[1]), messages)
        started=time.monotonic()
        response=super().chat(messages,system=system,tools=tools,**kw)
        self.trace.append('n2_fixed_wire',system=system,messages=messages,tools=tools,
            response={'text':response.text,'tool_calls':[{'name':c.name,'arguments':c.arguments} for c in response.tool_calls]},
            local_author_seconds=time.monotonic()-started,provider_calls=0,provider_usage=None)
        return response


class M06MatrixAuthor:
    """Fixed M06 decisions from original questions, public tickets and cards."""

    def __init__(self, trace=None):
        from tests.test_publication_runtime_semantics import _promotion_cost_author

        self.spec = json.loads(Path('scripts/testing/p08_real_matrix_contract.json').read_text('utf8'))['scenario_inputs']['M06']
        self.prompt_indices = {prompt: index for index, prompt in enumerate(self.spec['prompts'])}
        for stage in self.spec['upload_stages']:
            index = stage['before_prompt'] - 1
            prompt = self.spec['prompts'][index]
            footer = [f'分析文件: {name}' for name in stage['fixtures']]
            additions = [line for line in footer if line not in prompt.splitlines()]
            self.prompt_indices['\n'.join([prompt, *additions])] = index
        self.cost_author, self.cost_reviewer = _promotion_cost_author(self.spec['confirmations']['2'])
        self.cost_reviewer.review_originals.add(self.spec['prompts'][1])
        # Auxiliary clients may be separate instances after a cold restore.
        # Their fixed oracle comes from original inputs, never a main queue.
        from tests.support.publication_runtime import _NativeProductModel
        from tests.test_publication_runtime_semantics import (
            _AccountingModel,_ACCOUNTING_INITIAL_PERMIT,_ACCOUNTING_REUSE_PERMIT,_ACCOUNTING_RELOAD_PERMIT)
        self.reviewers={0:_NativeProductModel('',None,None,None,[],expected_result_available=False,
            authorization_permissions=('start_analysis',),review_original=self.spec['prompts'][0],
            terminal_content=[{'purpose':'limitation','text':'当前会话尚未载入 missing_orders，原分析尚未完成。下一步：请上传 missing_orders 对应文件。'}]),
            1:self.cost_reviewer}
        for index,permit in ((2,_ACCOUNTING_INITIAL_PERMIT),(3,_ACCOUNTING_REUSE_PERMIT),(4,_ACCOUNTING_RELOAD_PERMIT)):
            reviewer=_AccountingModel('m06_promo',net=96 if index==4 else 86,
                costs=['coupon_cost','channel_cost'],actions=[],permitted=permit)
            reviewer.review_originals.update(self.spec['prompts'])
            self.reviewers[index]=reviewer
        self.turns = {}
        self.trace = trace

    def chat(self, messages, system='', tools=None):
        from data_agent.agent.publication.live_review import INSTRUCTIONS
        from data_agent.agent.request_context import answer_request_text
        from tests.support.execution_authorization import is_authorization_request
        from tests.support.fixed_compaction import fixed_compaction_response
        summary=fixed_compaction_response(self,messages,system=system,tools=tools)
        if summary is not None:
            return summary

        if is_authorization_request(tools):
            doc = json.loads(messages[-1]['content'])
            index = self.prompt_indices[doc['current_request']['text']]
            reply = self.reviewers[index].chat(messages,system=system,tools=tools)
        elif system == INSTRUCTIONS:
            doc = json.loads(messages[-1]['content'])
            current = [self.prompt_indices[row['text']] for row in doc['parts'].values()
                       if row['kind'] == 'request' and row['text'] in self.prompt_indices]
            if not current:raise RuntimeError('M06 review has no current original question')
            index=max(current)
            reply=self.reviewers[index].review_live(doc)
        else:
            view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
            index = self.prompt_indices[answer_request_text(view, messages)]
            if index not in self.turns:
                self.turns[index] = self._primary(index, view, messages)
            reply = self.turns[index].chat(messages, system=system, tools=tools)

        if self.trace:
            self.trace.append('m06_model_response', index=index+1, provider_calls=0,
                proposed=[{'name':c.name,'args':c.arguments} for c in reply.tool_calls], text=reply.text)
        return reply

    def _primary(self, index, view, messages):
        from data_agent.llm.client import Response, ToolCall
        from tests.support.publication_runtime import _NativeProductModel
        from tests.test_publication_runtime_semantics import (
            _AccountingModel, _accounting_actions, _ACCOUNTING_INITIAL_PERMIT,
            _ACCOUNTING_RELOAD_PERMIT, _ACCOUNTING_REUSE_PERMIT,
        )

        if index == 0:
            source = _NativeProductModel('', None, None, None, [], [
                missing_orders_action()],
                expected_result_available=False, authorization_permissions=('start_analysis',),
                terminal_content=[{'purpose':'limitation',
                    'text':'当前会话尚未载入 missing_orders，原分析尚未完成。下一步：请上传 missing_orders 对应文件。'}],
                review_original=self.spec['prompts'][index])
            return source
        if index == 1:
            return self.cost_author

        costs = ['coupon_cost', 'channel_cost']
        if index == 3:
            actions = [('tool_search', {'keyword':'transform_data'})] + _accounting_actions('m06_promo', continuation=True)
            model = _AccountingModel('m06_promo', net=86, costs=costs, actions=actions, permitted=_ACCOUNTING_REUSE_PERMIT)
            model.review_originals.update(self.spec['prompts'])
            task, = [row for row in view['business_tasks']['tasks']
                     if row['original_text'].splitlines()[0] == self.spec['prompts'][2]]
            model.actions[1][1]['task_id'] = task['id']
            model.coalesce_tools = {'continue_analysis','transform_data'}
            model.batch_actions = True
            return model
        model = _AccountingModel('m06_promo', net=86 if index == 2 else 96, costs=costs, actions=[],
            permitted=_ACCOUNTING_INITIAL_PERMIT if index == 2 else _ACCOUNTING_RELOAD_PERMIT)
        model.review_originals.update(self.spec['prompts'])
        transform = _accounting_actions('m06_promo', continuation=True)[-1]
        if any(m.get('role') == 'user' and m.get('content', '').startswith('<confirmation_response') for m in messages[
                max(i for i, m in enumerate(messages) if m.get('role') == 'user'
                    and self.prompt_indices.get(m.get('content')) == index)+1:]):
            model.actions = [transform]
            return model
        ticket, = view['current_uploads']['uploads']
        assert ticket['filename'] == ('M06-promo.csv' if index == 2 else 'M06-promo-v2.csv')
        actions = _accounting_actions('m06_promo', source='upload:'+ticket['upload_id'], reload=index==4)
        dispatch = model.chat
        proposed = False

        def chat(messages, system='', tools=None):
            nonlocal proposed
            if '</accepted_answer_contract>\n' in system and not proposed:
                proposed = True
                model.actions = [transform]
                return Response(tool_calls=[ToolCall(f'm06_formula_{i}', name, args)
                                            for i,(name,args) in enumerate(actions)])
            return dispatch(messages, system=system, tools=tools)

        model.chat = chat
        return model
