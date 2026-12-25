"""Travel-star calibration. A gate sees only the previous gate's eligible photos."""
from math import sqrt, exp, isfinite
from statistics import fmean
from judging import DIMENSIONS, GENRES, MULTIPLIERS, score

def initial():
    return {'version':1,'dimensions':DIMENSIONS,'gates':{
        str(i):{'threshold':t,'factors':[1.0]*10,'genre_bias':{},'batches':0,'positive':0,'negative':0}
        for i,t in enumerate((65.,71.,76.),1)}}

def predict(g,genre,values,taste,mode='shoot'):
    base=[a*b*c for a,b,c in zip(GENRES[genre],MULTIPLIERS[mode],taste.get('genres',{}).get(genre,{}).get('factors',[1]*10))]
    value=score(values,base,g['factors'])
    delta=round(value+g['genre_bias'].get(genre,0)-g['threshold'],3)
    return {'ratingScore':value,'margin':delta,'yes':delta>=0}

def update(g,rows):
    # rows: genre, dimensions, actual flag and reliability. Never use filenames or item counts as features.
    pos=[r for r in rows if r[2]]
    neg=[r for r in rows if not r[2]]
    if not pos or not neg:
        return '仅有一类或没有可靠对照，保持原参数'
    def avg(pool,fn):
        return sum(fn(x)*x[3] for x in pool)/sum(x[3] for x in pool)
    p=sum(x[3] for x in pos); n=sum(x[3] for x in neg)
    balance=2*p*n/(p+n)
    alpha=balance/(balance+15)/sqrt(1+g['batches']*.5)
    # Equal class weight for feature contrasts. Use the residual after removing
    # a photograph's overall quality to avoid uniformly inflating all dimensions.
    rel=[]
    for i in range(10):
        def residual(x):return x[1][i]-fmean(x[1])
        rel.append(avg(pos,residual)-avg(neg,residual))
    def bound(x,m): return min(m,max(-m,x))
    g['factors']=[round(1+bound(f-1+alpha*0.32*bound(z,1),.35),6) for f,z in zip(g['factors'],rel)]
    # Only past predictions are used for intercept updates.
    def err(x):return x[2]-1/(1+exp(-x[4]/5))
    bias=avg(rows,err)
    g['threshold']=round(max(50,min(90,g['threshold']-alpha*10*bias)),3)
    for label in sorted(set(x[0] for x in rows)):
        these=[x for x in rows if x[0]==label]
        eff=sum(x[3] for x in these)
        change=alpha*8*eff/(eff+12)*(avg(these,err)-bias)
        g['genre_bias'][label]=round(bound(g['genre_bias'].get(label,0)+change,5),3)
    g['batches']+=1
    g['positive']+=len(pos)
    g['negative']+=len(neg)
    return '已学习'

def validate(state):
    """Accept only three complete, bounded, finite gates in the current dimension order."""
    def number(v, low, high):
        return type(v) in (int, float) and isfinite(v) and low <= v <= high
    if (not isinstance(state, dict) or state.get('version') != 1
            or state.get('dimensions') != DIMENSIONS or type(state.get('gates')) is not dict
            or set(state['gates']) != {'1', '2', '3'}):
        raise ValueError('不兼容的旅行权重')
    for gate in state['gates'].values():
        if not isinstance(gate, dict):
            raise ValueError('旅行权重格式错误')
        factors, bias = gate.get('factors'), gate.get('genre_bias')
        if (not number(gate.get('threshold'), 50, 90)
                or not isinstance(factors, list) or len(factors) != len(DIMENSIONS)
                or not all(number(v, .65, 1.35) for v in factors)
                or not isinstance(bias, dict)
                or not all(k in GENRES and number(v, -5, 5) for k, v in bias.items())):
            raise ValueError('旅行权重数据无效')
