"""Original chart aggregation fixtures and shared evidence serialization."""

import base64
import json
import struct

import pandas as pd


def _chart_aggregation_values(v):
 if isinstance(v,list):return [None if isinstance(x,float) and x!=x else x for x in v]
 code={'i1':'b','i2':'h','i4':'i','i8':'q','u1':'B','u2':'H','u4':'I','u8':'Q','f4':'f','f8':'d'}[v['dtype']];b=base64.b64decode(v['bdata']);return [None if isinstance(x,float) and x!=x else x for x in struct.unpack('<'+code*(len(b)//struct.calcsize(code)),b)]


def _chart_aggregation_frame(case):
 if case.startswith('count'):return pd.DataFrame({'group':['A','A','B','B','C'],'day':['2026-10-01','2026-10-01','2026-10-02','2026-10-02','2026-10-03'],'segment':['X']*5,'user_id':{'count_text':['alice','bob',None,'carol','dave'],'count_numeric':[1001,1002,None,1003,1004],'count_empty':[None]*5,'count_mixed':['alice',2,None,'carol',0]}[case]})
 return pd.DataFrame({'group':['A','A','B','B','C'],'day':['2026-10-01','2026-10-01','2026-10-02','2026-10-02','2026-10-03'],'amount':[2.,3.,None,None,0.],'segment':['X']*5})


def _chart_aggregation_args(case,dataset):
 typ=case if case in {'bar','line','pie','stacked_bar'} else 'bar'
 p={'chart_type':typ,'data':dataset,'x_col':'day' if typ=='line' else 'group','y_col':'user_id' if case.startswith('count') else 'amount','aggregation':'count' if case.startswith('count') else 'sum','title':'Actual aggregate '+case}
 if typ=='stacked_bar':p['color_col']='segment'
 return p


def save_chart_probe(directory, name, data):
    (directory / name).write_bytes(json.dumps(data, ensure_ascii=False, indent=2, default=str).encode())
