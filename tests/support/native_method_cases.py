"""Shared input frames, method arguments, and independent oracles for native analyses."""

import pandas as pd


# Independent arithmetic oracles; do not call pandas.corr/scipy correlation.
def _correlation_oracle(xs,ys,method):
    import math
    pairs=[(float(x),float(y)) for x,y in zip(xs,ys) if pd.notna(x) and pd.notna(y)]
    if len(pairs)<2:return None
    xs,ys=map(list,zip(*pairs))
    def ranks(values):
        return [(1+sum(v<x for v in values)+sum(v<=x for v in values))/2 for x in values]
    if method=="kendall":
        concordance=ties_x=ties_y=0
        total=len(xs)*(len(xs)-1)//2
        for i in range(len(xs)):
            for j in range(i):
                dx,dy=xs[i]-xs[j],ys[i]-ys[j]
                ties_x+=dx==0;ties_y+=dy==0
                concordance+=(dx*dy>0)-(dx*dy<0)
        denominator=math.sqrt((total-ties_x)*(total-ties_y))
        return round(concordance/denominator,4) if denominator else None
    if method=="spearman":xs,ys=ranks(xs),ranks(ys)
    ax,ay=sum(xs)/len(xs),sum(ys)/len(ys)
    covariance=sum((x-ax)*(y-ay) for x,y in zip(xs,ys))
    denominator=math.sqrt(sum((x-ax)**2 for x in xs)*sum((y-ay)**2 for y in ys))
    return round(covariance/denominator,4) if denominator else None


def _correlation_frame():
    return pd.DataFrame({"x":[1,2,3,4,5,6],"y":[1,4,2,5,3,6],
        "weak":[1,-1,-1,-1,-1,1],"constant":[7]*6,
        "sparse":[1,None,3,None,5,None],"category":["a","b"]*3})


def _did_frame(*,missing=None,singleton=False):
    cells={(0,0):10,(0,1):11,(1,0):20,(1,1):25}
    return pd.DataFrame([{"treat":t,"period":p,"outcome":v+d} for (t,p),v in cells.items() if (t,p)!=missing for d in ([0] if singleton else [-1,1])])


def _ab_frame(case="independent"):
    if case in {"paired","one_pair","unpaired_units"}:
        units=[1,2,3,1,2,3] if case=="paired" else [1,2,3,1,4,5] if case=="one_pair" else [1,1,2,3,3,4]
        return pd.DataFrame({"group":["A"]*3+["B"]*3,"amount":[10,20,30,11,23,35],"unit":units})
    values=[1,2,3,4,5,6] if case=="independent" else [1]*3+[2]*3
    return pd.DataFrame({"group":["A"]*3+["B"]*3,"amount":values})


def _ml_frame(classification=False,labels=(2,3)):
    return pd.DataFrame({"x":[i%7 for i in range(40)],"z":[i%5 for i in range(40)],
                         "target":[labels[i%len(labels)] if classification else 2*(i%7)+(i%5)+.25*(i%3) for i in range(40)]})


def _cohort_axis_frame():
    return pd.DataFrame({"user":["u1","u1","u2","u3"],"day":["2026-01-01","2026-03-01","2026-01-15","2026-02-01"],"type":["open","pay","open","open"]})


def _contribution_frame(case="regular"):
    frame=pd.DataFrame({"day":["2026-09-01","2026-09-01","2026-10-01","2026-10-01"],"group":["A","B","A","B"],"amount":[10.,30.,20.,50.]})
    if case=="new":frame=pd.DataFrame({"day":["2026-09-01","2026-10-01","2026-10-01"],"group":["A","A","B"],"amount":[10.,20.,100.]})
    elif case=="gone":frame=pd.DataFrame({"day":["2026-09-01","2026-09-01","2026-10-01"],"group":["A","B","A"],"amount":[20.,100.,10.]})
    elif case=="missing":frame.loc[4]=["bad","B",100.];frame.loc[5]=[None,"B",100.];frame.loc[6]=["2026-09-01",None,None]
    return frame


def _contribution_args(aggregation="mean",name="orders"):
    return {"name":name,"metric":"amount","dimension":"group","date_col":"day","period_a":"2026-09-01~2026-09-01","period_b":"2026-10-01~2026-10-01","agg_func":aggregation}


# Approved factor boundaries: the actual producer and the closed publication path.
def _factor_frame(case="regular"):
    import itertools
    rows=list(itertools.product([-1.,1.],repeat=3))*2
    frame=pd.DataFrame(rows,columns=["x","z","noise"])
    frame["amount"]=2*frame.x+3*frame.z+frame.noise
    frame["unit"]=["U"+str(i//2) for i in range(len(frame))]
    frame["time"]=["2026-09-01","2026-09-02"]*(len(frame)//2)
    if case=="constant":frame["amount"]=1.
    if case=="collinear":frame["z"]=2*frame.x
    if case=="excluded":frame["constant"]=1.;frame["text"]="unknown"
    if case=="missing":
        frame["z"]=frame.z.astype(object)
        frame.loc[0,"x"]=None;frame.loc[1,"amount"]=float("inf");frame.loc[2,"z"]="bad"
    if case=="short":frame=frame.iloc[:3].copy()
    if case=="scope":
        frame.loc[0,"unit"]=None;frame.loc[1,"time"]="bad";frame.loc[2,"time"]=None
    return frame


def _factor_args(name="orders",**extra):
    return dict(name=name,target_col="amount",features="x,z",**extra)


def _time_series_frame(case="linear"):
    frame=pd.DataFrame({"day":pd.date_range("2026-09-01",periods=30),"amount":[float(i) for i in range(1,31)]})
    if case=="zero":frame["amount"]=[0.]*15+[10.]*15
    if case=="constant":frame["amount"]=1.
    if case=="many":frame=pd.DataFrame({"day":pd.date_range("2026-09-01",periods=40),"amount":[float(i*i) for i in range(1,41)]})
    if case=="missing":
        frame["day"]=frame.day.astype(object);frame.loc[0,"day"]="bad";frame.loc[1,"amount"]=float("inf");frame.loc[2,"amount"]=None;frame.loc[3,"day"]=None
    if case=="irregular":frame=pd.DataFrame({"day":pd.to_datetime(["2026-09-01","2026-09-01","2026-09-10","2026-09-20"]),"amount":[1.,2.,3.,4.]})
    if case=="short":frame=frame.iloc[:2].copy()
    return frame


def _time_series_args(name="orders",**extra):return dict(name=name,date_col="day",value_col="amount",**extra)


# Forecast 46/47: independent time/range/band oracles against the real producer.
def _forecast_frame(case="hourly"):
    import numpy as np
    f=pd.DataFrame({"day":pd.date_range("2026-09-01",periods=30,freq="h" if case=="hourly" else "D"),"amount":np.arange(1.,31.)})
    if case=="single":f["amount"]=np.arange(1.,31.)+5*np.sin(np.arange(30))
    if case=="missing":
        bad=pd.DataFrame({"day":[None,"bad",f.day.iloc[0],f.day.iloc[0],f.day.iloc[0]],"amount":[1.,2.,None,"bad",float("inf")]})
        f=pd.concat([f,bad],ignore_index=True)
    if case=="duplicates":f=pd.concat([f,f],ignore_index=True)
    if case=="short":f=f.iloc[:19].copy()
    if case=="irregular":f=f.drop(index=8).reset_index(drop=True)
    if case=="all_bad":f["amount"]=float("inf")
    return f


def _forecast_args(name="orders",case="hourly",**kwargs):return dict(name=name,date_col="day",target_col="amount",periods=1 if case=="single" else 3,**kwargs)


# Period comparison 48: sums retain their real numerical inputs and scope.
def _periods_frame(case="regular"):
    f=pd.DataFrame({"day":pd.date_range("2026-09-01",periods=4),"amount":[10.,20.,30.,40.],"group":["A","B","A","B"]})
    if case=="missing":f.loc[0,"amount"]=None
    if case=="unknown":f.loc[:1,"amount"]=None
    if case=="nonfinite":f.loc[0,"amount"]=float("inf")
    if case=="zero":f.loc[:1,"amount"]=0.
    if case=="text":f["amount"]=["10","20","30","40"]
    if case=="invalid_date":f=pd.concat([f,pd.DataFrame({"day":["bad",None],"amount":[1000.,2000.],"group":["A","B"]})],ignore_index=True)
    if case=="new_group":f.loc[1,"group"]="A"
    return f


def _periods_args(name="orders",**kw):return dict(name=name,date_col="day",metrics="amount",period_a="2026-09-01~2026-09-02",period_b="2026-09-03~2026-09-04",**kw)
