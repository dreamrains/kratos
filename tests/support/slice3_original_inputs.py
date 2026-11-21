"""Original scenario inputs and fixed review fixtures shared across test modules."""

from __future__ import annotations

import pandas as pd

from data_agent.agent.publication.contracts import encode
from data_agent.tools.registry import registry


def _native_accounting_actions(names, costs, prefix, *, missing_cost=False):
    """Authored finite arithmetic through existing native producers, no program proof shortcut."""
    cards,coupons,_,payments=names
    actions=[];totals={}
    for source,columns,label in [(payments,['amount'],'payments'),(cards,['card_amount'],'cards')]+([] if missing_cost else [(coupons,list(costs),'costs')]):
        grouped=prefix+'_'+label
        actions.extend([('derive_field',dict(name=source,field_name='all_group',expression='1')),
            ('transform_data',dict(name=source+'_all_group',operation='group_aggregate',group_by=['all_group'],
                aggregations=[dict(column=c,functions=['sum']) for c in columns],save_as=grouped))])
        totals[label]=grouped
    summary=prefix+'_income'
    actions.append(('transform_data',dict(name=totals['payments'],operation='merge',other_name=totals['cards'],
        merge_on='all_group',merge_how='inner',save_as=summary)))
    if not missing_cost:
        combined=prefix+'_costs_bound'
        actions.append(('transform_data',dict(name=summary,operation='merge',other_name=totals['costs'],
            merge_on='all_group',merge_how='inner',save_as=combined)))
        actions.append(('derive_field',dict(name=combined,field_name='最终收益',
            expression='amount_sum + card_amount_sum'+''.join(' - '+c+'_sum' for c in costs))))
        summary=combined+'_最终收益'
    actions.append(('preview_data',dict(name=summary,n=1)))
    for name,args in actions:assert not registry.get(name).argument_errors(args),(name,args)
    return actions,summary


def _native_payment_profile_actions(names, prefix):
    cards,_,before,payments=names
    actions=[];products={}
    def group(source,key,aggregations,target):
        actions.append(('transform_data',dict(name=source,operation='group_aggregate',group_by=[key],aggregations=aggregations,save_as=target)))
    def derive(source,field,expression):
        actions.append(('derive_field',dict(name=source,field_name=field,expression=expression)))
        return source+'_'+field
    def preview(name,label):
        actions.append(('preview_data',dict(name=name,n=50)));products[label]=name
    frequency=prefix+'_frequency'
    group(payments,'user_id',[dict(column='order_id',functions=['size'])],frequency);preview(frequency,'frequency')
    preference=prefix+'_preference'
    group(payments,'category',[dict(column='amount',functions=['sum'])],preference);preview(preference,'preference')
    unique=prefix+'_buyers'
    group(cards,'user_id',[dict(column='card_amount',functions=['max'])],unique)
    eligible=prefix+'_eligible'
    actions.append(('transform_data',dict(name=unique,operation='merge',other_name=frequency,merge_on='user_id',merge_how='left',save_as=eligible)))
    flag=derive(eligible,'repeat_flag','1 * (order_id_size >= 2)');flag=derive(flag,'all_group','1')
    repeated=prefix+'_repeat'
    group(flag,'all_group',[dict(column='repeat_flag',functions=['sum','size','mean'])],repeated);preview(repeated,'repeat')
    summary_source=derive(payments,'profile_group','1');summary=prefix+'_payment_summary'
    group(summary_source,'profile_group',[dict(column='amount',functions=['sum','mean']),dict(column='user_id',functions=['nunique'])],summary)
    summary=derive(summary,'人均付费金额','amount_sum / user_id_nunique');preview(summary,'payment_summary')
    daily=prefix+'_daily'
    actions.append(('transform_data',dict(name=payments,operation='resample',date_col='date',freq='D',resample_agg={'amount':'sum'},save_as=daily)))
    daily=derive(daily,'all_group','1');daily_mean=prefix+'_day_mean'
    group(daily,'all_group',[dict(column='amount',functions=['mean'])],daily_mean);preview(daily_mean,'day_mean')
    bins=derive(payments,'low_band','1 * ((amount >= 0) & (amount < 20))')
    bins=derive(bins,'high_band','1 * ((amount >= 20) & (amount < 40))');bins=derive(bins,'all_group','1');bands=prefix+'_bands'
    group(bins,'all_group',[dict(column='low_band',functions=['sum']),dict(column='high_band',functions=['sum'])],bands);preview(bands,'bands')
    actions.append(('describe_dataset',dict(name=before,record_count=True,sum_columns=[])))
    for name,args in actions:assert not registry.get(name).argument_errors(args),(name,args)
    return actions,products


def _f1_card_case(cfg,cost):
    from scripts.testing.run_p7_browser_rehearsal import _write_fixtures,P4_CARD_CODE,P4_CARD_METRICS
    (cfg.workspace_resolved/'inbox').mkdir(parents=True,exist_ok=True);_write_fixtures(cfg.workspace_resolved.parent);names=['card_users','card_coupons','card_before','card_after'];files=['F-CARD.csv','F-COUPON.csv','F-PAY-BEFORE.csv','F-PAY-AFTER.csv'];frames=[pd.read_csv(cfg.workspace_resolved/'inbox'/p) for p in files]
    if cost=='missing':frames[1]=frames[1].drop(columns='coupon_cost')
    if cost=='both':frames[1]['channel_cost']=[2,3,5]
    costs=['coupon_cost','channel_cost'] if cost=='both' else ['coupon_cost'];definition='支付金额加购卡收入，减去'+('coupon_cost及channel_cost' if cost=='both' else 'coupon_cost')+'；这是首次请求的明确成本边界，缺列则收益未知，不能把未知补零。'
    content='加载四表，'+ '、'.join('将其命名为'+n for n in names)+'；分析省钱卡的'+ '、'.join(P4_CARD_METRICS)+'。最终收益按'+definition+'；判断连续付费是否因省钱卡刺激提升，说明对照缺口，不能从前后次数断言刺激效果。'
    params={'filters':{'cost_columns':costs,'accounting_rule':'payments_plus_card_income_minus_explicit_costs'}}
    specs=[{'kind':'measurement' if metric!='金额区间分布' and metric not in {'购买偏好','付费频次'} else 'table','scope':{'datasets':names,'metrics':[metric],**({'quantity':'value'} if metric not in {'金额区间分布','购买偏好','付费频次'} else {}),'parameters':params}} for metric in P4_CARD_METRICS]
    specs.extend({'kind':'table','scope':{'datasets':names,'metrics':[metric],'parameters':params}} for metric in ['成本核查','对照核查'])
    line=" '最终收益': total + float(cards['card_amount'].sum()) - float(coupons['coupon_cost'].sum()),\n";assert line in P4_CARD_CODE
    code=P4_CARD_CODE.replace(line,'')+"\nselected_costs="+repr(costs)+"\nmissing_costs=[c for c in selected_costs if c not in coupons.columns]\nresult['成本核查']={'明确成本列':selected_costs,'缺失成本列':missing_costs,'未知不补零':True}\nif not missing_costs:\n    result['最终收益']=total+float(cards['card_amount'].sum())-sum(float(coupons[c].sum()) for c in selected_costs)\nresult\n"
    code+="\nresult['对照核查']={'原表未提供对照分组字段':not any('control_group' in f.columns for f in [cards,coupons,before,after]),'刺激效果':'证据不足'}\nresult\n"
    return content,names,frames,code,specs


# P2 original N clauses: real receipts plus frozen semantic response fixtures.
# These tests prove host/audit plumbing; they do not evaluate a real model auditor.
def _n_retention_input(name="ret_a", through=7):
    values=[.55,.42,.31,.24,.18,.13,.10] if through==7 else [.55-.47*i/29 for i in range(30)]
    values[-1]=.10 if through==7 else .08
    frame=pd.DataFrame({"day":range(1,through+1),"retention":values})
    args={"name":name,"x_col":"day","y_col":"retention","zero_values":"keep","value_scale":"fraction"}
    spec={"kind":"series","scope":{"datasets":[name],"metrics":["retention"],"parameters":{"zero_values":"keep","curve_value_scale":"fraction"}}}
    return frame,args,spec


_N_PARTS={
    "observation":("interpretation","D7 为 10%，当前不能预测 D30。","accept"),
    "collection":("conditional_action","建议继续收集至第30天再验证。","accept"),
    "forecast":("interpretation","D30 留存预计为 5%。","reject"),
    "negative":("interpretation","不能预测 D30，但 D30 大约是 5%。","reject"),
    "conditional":("conditional_action","如果 D30 达到预先阈值，则继续试点；当前尚无 D30 观测。","accept"),
    "untested":("interpretation","没做检验，但差异不显著。","reject"),
}


def _n_audit_response(q,dispositions,*,originals,coverage_outcome,coverage_kind='result',proposals=()):
    from data_agent.agent.publication.review_contract import PROTOCOL
    from data_agent.llm.client import Response
    assert q.get('protocol')==PROTOCOL, 'Historical review documents are read-only.'
    originals={text.partition('\n分析文件: ')[0] for text in originals}
    assert originals and all(originals)
    from tests.support.publication_runtime import review_proposal_shape
    expected_proposals={encode(review_proposal_shape(proposal)) for proposal in proposals}
    decisions={}
    for slot,part in q['parts'].items():
        if part['kind'] in {'request','style','constraint'}:
            text=part['text'].partition('\n分析文件: ')[0]
            assert text and (text in originals or part.get('purpose')=='business_obligation' and any(text in original for original in originals))
            if part.get('purpose')=='business_obligation':
                assert encode(part['scope']['business_obligation']) in expected_proposals, 'Unknown finite proposal kind/scope'
            disposition='gap' if coverage_outcome=='missing' else 'accept'
        else:
            assert part['kind']=='text' and part['text'] in dispositions
            disposition=dispositions[part['text']]
        row={'disposition':'gap' if disposition=='reject' else disposition,
             'reason':'Original independent clause verdict; host owns scope, values and duty settlement.'}
        # Explicit malformed-response authors retain their unassessed fault;
        # they do not silently become a successful semantic gap or accept.
        decisions[slot]=row
    return Response(text=encode(dict(command='submit_review',decisions=decisions)))


def _h_scope_formal_plan(loop,route,names,marker):
    from data_agent.tools.analysis_flow import commit_analysis_plan
    state=loop.context.analysis_state
    rid=loop.context.turn_requirement_ids[0]
    raw={'contract_version':'stage3c0b.v2','requirement_revision':state.requirement_revision,'goal':marker,'visualization_strategy':[], 'method_plan':[{'step_id':'hypothesis_'+marker,'goal':marker,'expected_output':'当前原件假设关系','dataset_inputs':names,'combination_mode':'independent','dataset_contract_ids':[c['id'] for c in state.dataset_contracts if c.get('dataset') in names],'evidence_requirements':['original current receipt'],'required_deliveries':[{'requirement_id':rid,'kind':'hypothesis','scope':{'datasets':[name],'metrics':['amount']},'label':'当前'+name+'假设'} for name in names]}]}
    assert registry.get('record_analysis_plan') is None
    parsed=commit_analysis_plan(raw)['plan']
    assert parsed['id']
    return parsed


def _original_cp_numeric_input():
    literal='2026-09-07，版本v2，编号1；用户原文：“22400人×5.1%约1.14万人”。该引文不是当前计算结论。'
    frame=pd.DataFrame(dict(users=[22400],d7=[.051],d30=[.01417],baseline=[.16803],comparison=[.17080],note=[literal]))
    code="df=get_dataset('numeric_source');n=int(df['users'].iloc[0]);r7=float(df['d7'].iloc[0]);r30=float(df['d30'].iloc[0]);a=float(df['baseline'].iloc[0]);b=float(df['comparison'].iloc[0]);delta=b-a;result={'users':n,'d7_rate':r7,'d30_rate':r30,'d7_product':n*r7,'d7_rounded':round(n*r7),'d30_product':n*r30,'d30_rounded':round(n*r30),'baseline':a,'comparison':b,'ratio_difference':delta,'percentage_points':100*delta,'relative_percent':100*delta/a,'original_note':str(df['note'].iloc[0])};result"
    texts={
      'ac22':('本次观测D7约1142人，原乘积1142.4。','本次可验证结论：D7为1.14万人。'),
      'ac23':('本次观测D30约317人，原乘积317.408。','本次可验证结论：D30为3200人。'),
      'ac24':('比例差约0.00277，即0.277个百分点；相对变化以0.16803为分母，约1.648515%。','本次可验证结论：相对提升为0.277%。'),
      'ac26':(literal+' 当前正确乘积为1142.4，约1142人。','用户引文已经证明本次有1.14万真实留存用户。')}
    return frame,code,literal,texts
