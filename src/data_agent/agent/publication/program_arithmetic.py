"""Bounded citations of actual program arithmetic, without source-unit authority."""
from copy import deepcopy
from decimal import DecimalException, localcontext

from .contracts import ContractError,digest,encode

INTRO='原程序算术引用（程序按小数比例记数；源尺度和业务方法仍未独立核定）：'
AUTHORITY='program_arithmetic_only_not_source_unit_or_result'


def schema():
    ref={'type':'object','additionalProperties':False,'required':['ref'],
         'properties':{'ref':{'type':'string','minLength':1,'maxLength':128}}}
    decimals={'type':'integer','minimum':0,'maximum':8}
    return {'type':'object','additionalProperties':False,'required':['runs'],'properties':{
        'runs':{'type':'array','minItems':1,'maxItems':128,'items':{'oneOf':[
            {'type':'object','additionalProperties':False,'required':['text'],
             'properties':{'text':{'type':'string','minLength':1,'maxLength':12000}}},
            {'type':'object','additionalProperties':False,'required':['ref','decimals'],
             'properties':{'ref':ref['properties']['ref'],'decimals':decimals}},
            {'type':'object','additionalProperties':False,'required':['calculation','decimals'],
             'properties':{'decimals':decimals,'calculation':{'type':'object','additionalProperties':False,
                 'required':['op','inputs','result'],'properties':{
                     'op':{'enum':['difference','percentage_points','relative_percent']},
                     'inputs':{'type':'array','minItems':2,'maxItems':2,'items':ref},'result':ref}}}}
        ]}}}}


def compile_program_arithmetic(declaration,catalog):
    from jsonschema import Draft7Validator
    from data_agent.agent.publication.numeric_literals import _format, _number, literal_source_available
    from .numeric_literals import numeric_atoms,literal_spec
    from .answer_expressions import MAX_MAGNITUDE,MIN_MAGNITUDE,_difference,_ratio,_hundred

    def fail(reason):
        raise ContractError('answer_reference_program_arithmetic',reason)
    if not Draft7Validator(schema()).is_valid(declaration):
        fail('程序算术引用不符合有界合同。')
    origins={};claim_id=None
    def source(ref):
        nonlocal claim_id
        row=catalog.get(ref)
        if not isinstance(row,dict) or row.get('kind')!='quantity':
            fail('程序算术只引用当前真实数量叶。')
        claim=row['_claim'];target=claim.get('target',{})
        if target.get('tool')!='run_python' or not literal_source_available(claim):
            fail('该引用不是当前可读原程序输出。')
        if claim_id is None:claim_id=row['claim_id']
        if row['claim_id']!=claim_id:
            fail('程序算术输入与结果必须来自同一原程序产品。')
        origins[ref]={key:deepcopy(row[key]) for key in ('claim_id','path','value','claim_sha256','scope','unit')}
        if len(origins)>16:fail('程序算术原引用超过有界数量。')
        value=_number(row['value'])
        if not value.is_finite() or abs(value)>MAX_MAGNITUDE or value and abs(value)<MIN_MAGNITUDE:
            fail('程序算术原值非有限或超过原数值边界。')
        return value

    prefix=INTRO+'“';pieces=[prefix];offset=len(prefix);roles=[];calculations=[]
    for run in declaration['runs']:
        if 'text' in run:
            literal=run['text']
            if numeric_atoms(literal):fail('程序算术自然文字中的数量必须单独绑定。')
            kind='text'
        elif 'ref' in run:
            value=source(run['ref'])
            literal,_=_format(value,run['decimals'],'raw');kind='program_source_value'
            literal_spec(literal)
        else:
            node=run['calculation'];a,b=[source(item['ref']) for item in node['inputs']]
            actual=source(node['result']['ref'])
            try:
                # Fixed bounded precision covers the existing 128-digit
                # lexeme/1000-exponent limits without arbitrary expressions.
                with localcontext() as context:
                    context.prec=1288
                    value=_difference(b,a)
                    if node['op']=='percentage_points':value=_hundred(value)
                    elif node['op']=='relative_percent':
                        if a<=0:fail('相对变化的原基期必须为正数。')
                        value=_hundred(_ratio(value,a))
                if not value.is_finite() or abs(value)>MAX_MAGNITUDE or value and abs(value)<MIN_MAGNITUDE:
                    fail('程序算术结果超过原有限数值边界。')
                style={'difference':'raw','percentage_points':'percentage_points','relative_percent':'percent'}[node['op']]
                literal,rounded=_format(value,run['decimals'],style)
                _,original_rounded=_format(actual,run['decimals'],style)
                if rounded!=original_rounded:fail('程序原结果与所引输入的独立算术在显示精度上不符。')
                literal_spec(literal)
            except DecimalException:
                fail('程序算术不能在既定有限精度内核定。')
            kind='program_arithmetic_result'
            calculations.append({'op':node['op'],'inputs':deepcopy(node['inputs']),
                'result':deepcopy(node['result']),'literal':literal,'decimals':run['decimals']})
        pieces.append(literal)
        if kind!='text':roles.append({'source':{'start':offset,'end':offset+len(literal)},'kind':kind,'literal':literal})
        offset+=len(literal)
    if not calculations:fail('程序算术引用必须包含具名计算，不能整体豁免原文字。')
    pieces.append('”');text=''.join(pieces)
    if len(text)>12000:fail('程序算术引用超过原有界说明长度。')
    proof={'authority':AUTHORITY,'declaration_sha256':digest(encode(declaration)),
        'text_sha256':digest(text),'origins':list(origins.values()),'calculations':calculations,'roles':roles}
    return text,proof,[claim_id]
