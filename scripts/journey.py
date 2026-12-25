"""Album-relative travel culling. Decisions and feedback stay outside the feature builder."""
from collections import Counter, defaultdict
from math import isfinite, sqrt
from statistics import fmean
import ladder
from judging import GENRES, require

ROLES = dict(T="出发与交通", L="地标与地方特征", P="人物与地点", H="人物与互动",
             E="活动与表演", C="饮食展品与细节", N="自然与动物", O="普通场景", X="资料或不可用")
PRIOR = dict(T=71, L=65, P=78, H=73, E=77, C=64, N=61, O=48, X=25)
DEFAULT = dict(人像="H", 家庭纪实="H", 街头人文="O", 建筑="L", 夜景星空="N", 风光="N",
               体育动作="E", 演出="E", 婚礼活动="E", 野生动物="N", 宠物="N", 静物美食="C", 微距="C")
NAMES = ["纪念线索", "场景代表性", "近似组相对表现", "画面独特性"]
WEIGHTS = [[3.6, 2.9, 3.0, 1.2], [2.6, 2.1, 3.6, .9], [2.1, 1.7, 3.7, .7]]


def bounded(x, lo, hi):
    return max(lo, min(x, hi))


def initial():
    state = ladder.initial()
    state["journey"] = {"version": 1, "signals": NAMES.copy()}
    for t, threshold in enumerate((65., 68., 69.), 1):
        state["gates"][str(t)].update(threshold=threshold, context=WEIGHTS[t-1].copy(), role_bias={})
    return state


def validate(state):
    ladder.validate(state)
    if state.get("journey") != {"version": 1, "signals": NAMES}:
        raise ValueError("场景参数缺失或版本不兼容")
    def number(x, lo, hi):
        return type(x) in (int, float) and isfinite(x) and lo <= x <= hi
    if "selection_policy" in state:
        require(state["selection_policy"] == POLICY, "未知的旅行分级策略")
    for stage,g in state["gates"].items():
        require(("history" in g) == ("selection_policy" in state and stage in ("1", "3")),
                "旅行门槛策略与历史计数不一致")
        check_history(g, int(stage))
        w, b = g.get("context"), g.get("role_bias")
        require(isinstance(w, list) and len(w) == len(NAMES) and all(number(v, 0, 8) for v in w)
                and isinstance(b, dict) and all(k in ROLES and number(v, -4, 4) for k, v in b.items())
                and all(type(g.get(k)) is int and g[k] >= 0 for k in ("batches", "positive", "negative")),
                "旅行场景权重数据无效")


def anchors(rows, visual):
    grouped = defaultdict(list)
    for p in rows:
        q = visual[p["id"]]
        grouped[q["scene"]].append(p["id"])
    return {s: max(ids, key=lambda pid: visual[pid]["typical"] + .15*visual[pid]["visual"])
            for s, ids in grouped.items()}


def context_input(rows, centers, payload):
    require(type(payload) is dict and set(payload) <= {"anchors", "photos"}, "场景输入应为 anchors 和 photos 对象")
    roles, notes = payload.get("anchors", {}), payload.get("photos", {})
    require(type(roles) is dict and set(roles) <= set(centers.values()) and
            all(type(c) is str and c in ROLES for c in roles.values()), "请核对场景代表编号和角色")
    require(type(notes) is dict and set(notes) <= {p["id"] for p in rows}, "请核对单张场景编号")
    for rec in notes.values():
        require(type(rec) is dict and set(rec) <= {"role", "memory", "note"}
                and ("role" in rec or "memory" in rec)
                and ("role" not in rec or (type(rec["role"]) is str and rec["role"] in ROLES))
                and ("memory" not in rec or type(rec["memory"]) is int and 1 <= rec["memory"] <= 9)
                and type(rec.get("note")) is str and 0 < len(rec["note"].strip()) <= 240,
                "逐张修正应提供角色或 1–9 整数纪念分，并写出可核对的简短依据")
    return roles, notes


def describe(rows, visual, payload=None):
    """Build once on the full shoot. Later gates use the same peers, never the labelled subset."""
    centers = anchors(rows, visual)
    roles, notes = context_input(rows, centers, {} if payload is None else payload)
    groups, scenes = defaultdict(list), defaultdict(list)
    out = {}
    mean_quality = fmean(fmean(p["scores"])*10 for p in rows)
    # Only partly compensate for systematic differences in scoring between shoots.
    shift = bounded((62-mean_quality)*len(rows)/(70+len(rows)), -4., 4.)
    for p in rows:
        pid = p["id"]
        v, a = visual[pid], p["scores"]
        scene, group = v["scene"], v["group"]
        anchor = centers[scene]
        note = notes.get(pid, {})
        label = note.get("role", roles.get(anchor))
        role = label or DEFAULT.get(p["genre"], "O")
        quality = fmean(a)
        story = 10*(.39*a[7]+.26*a[8]+.20*a[1]+.15*a[9])
        prior = PRIOR[role] if label else .5*PRIOR[role]+.5*62
        memory = .45*prior + .40*story + .15*(100*v["novelty"])
        if "memory" in note:
            memory = .25*memory+.75*(10*note["memory"])
        # Within a burst prefer a gesture fitting the scene over a small increase in contrast.
        pk = .40*quality + .20*a[1]+.14*a[7]+.10*a[6]+.10*a[0]+.06*a[2] + .18*v["visual"]
        represent = .34*100*v["typical"] + .26*10*a[6] + .20*10*a[0] + .20*10*a[2]
        out[pid] = dict(scene=scene, group=group, anchor=anchor, role=role, manual=bool(label),
                        memory=round(memory, 2), represent=round(represent, 2), pk=round(pk, 4),
                        novelty=v["novelty"], visual=v["visual"], shift=round(shift, 4),
                        note=note.get("note",""), explicit="memory" in note)
        scenes[scene].append(pid)
        groups[group].append(pid)
    for ids in groups.values():
        ids.sort(key=lambda i: -out[i]["pk"])
        best = out[ids[0]]["pk"]
        center = fmean(out[i]["pk"] for i in ids)
        for j, i in enumerate(ids):
            q = out[i]
            # Equal evidence gets equal rank. Stable order only decides the display position.
            if not j or q["pk"] != out[ids[j-1]]["pk"]:
                rank = j+1
            # Differences below a fraction of one assessment point are weak evidence.
            # The ordinal rank is useful for inspection but is not itself a score jump.
            delta = best-q["pk"]
            relative = bounded((q["pk"]-center)*2.5-.35*delta, -1., 1.)
            close = len(ids)>1 and delta<=.15 and best-out[ids[1]]["pk"]<=.15
            q.update(rank=rank, size=len(ids), close=close, relative=round(relative,4))
    for ids in scenes.values():
        def salience(i):
            q = out[i]
            return q["pk"]*6+.29*q["represent"]+.11*q["memory"]
        best = max(map(salience, ids))
        center = fmean(map(salience, ids))
        for i in ids:
            q = out[i]
            q["lead"] = salience(i)==best
            q["sceneSize"] = len(ids)
            rep = (q["represent"]-62)/20
            if len(ids)>1:
                rep += bounded((salience(i)-center)/6, -.4, .65)
            if len(ids)==1:
                rep *= .5
            q["signals"] = [round(bounded(x,-1.6,1.6),4) for x in
                            ((q["memory"]-62)/15, rep, q["relative"], (q["novelty"]-.5)*2)]
    return out


def predict(g, t, p, q, taste):
    """Use a raw, unlabelled photo or a single independent re-review. No previous decision as input."""
    base = ladder.predict(g, p["genre"], p["scores"], taste)
    value = base["ratingScore"] + g["genre_bias"].get(p["genre"],0)
    review = p.get("review") if t>1 else None
    if review is not None:
        require(type(review) is int and 1 <= review <= 9, "复评分需为 1–9")
        value = .68*value + .32*10*review
    gain = sum(a*b for a,b in zip(q["signals"], g["context"]))
    if q["manual"]:
        gain += g["role_bias"].get(q["role"],0.)
    # A scene assignment is evidence, never an automatic star or veto.
    gain = bounded(gain,-10,10)
    adjust = q["shift"]*(1. if t==1 else .55)
    result = round(value+gain+adjust,3)
    margin = round(result-g["threshold"],3)
    flags = []
    if t==1 and margin<0:
        if margin>=-4:
            flags.append("门槛附近")
        if q["lead"] and q["role"]!="X" and (q["sceneSize"]>1 or q["memory"]>=64) and value>=43:
            flags.append("场景代表")
        if q["rank"]==1 and q["size"]>1 and value>=51:
            flags.append("近似组首选")
        if q["close"] and q["rank"]<=2 and value>=50:
            flags.append("近似组前两名接近")
        if q["memory"]>=71 or q["role"] in ("T","E") and q["lead"] or q["explicit"] and q["memory"]>=65:
            flags.append("纪念线索")
    return dict(score=result,margin=margin,yes=margin>=0,reserve=flags,base=round(value,3),gain=round(gain,3))


def update(g, t, records):
    """Advance exactly one stage after its predictions have been recorded.
    records are tuples (photo, context, frozen_prediction, label, reliability).
    """
    def side(rows, fn):
        return sum(fn(x)*x[4] for x in rows)/sum(x[4] for x in rows)
    def both(rows):
        return ([x for x in rows if x[3]==1],[x for x in rows if x[3]==0])
    require(all(y in (0,1) and r in (1.,.5) for p,q,pred,y,r in records),"无效的学习标签或样本权重")
    pos, neg = both(records)
    if not pos or not neg:
        return "单一类别或无有效对照，参数不变"
    # Keep the ten-dimensional learner and add bounded, class-balanced contrasts.
    n1,n0 = [sum(x[4] for x in bucket) for bucket in (pos,neg)]
    evidence = 2*n1*n0/(n1+n0)
    rate = evidence/(evidence+22)/sqrt(1+g["batches"]*.45)
    previous = g["threshold"]
    resp = ladder.update(g,[(p["genre"],p["scores"],y,r,pred["margin"])for p,q,pred,y,r in records])
    for i,w in enumerate(g["context"]):
        delta = side(pos,lambda x:x[1]["signals"][i])-side(neg,lambda x:x[1]["signals"][i])
        origin = WEIGHTS[t-1][i]
        g["context"][i] = round(bounded(w+rate*1.3*delta,.45*origin,1.8*origin),6)
    for role in ROLES:
        a = sum(x[4] for x in pos if x[1]["manual"] and x[1]["role"]==role)
        b = sum(x[4] for x in neg if x[1]["manual"] and x[1]["role"]==role)
        if a+b:
            signal = (a-(a+b)*n1/(n1+n0))/(a+b+12)
            g["role_bias"][role] = round(bounded(g["role_bias"].get(role,0)+rate*9*signal,-4,4),5)
    # Do not let an album with thousands of discarded frames move the intercept by itself.
    midpoint = (side(pos,lambda x:x[2]["score"])+side(neg,lambda x:x[2]["score"]))/2
    target = midpoint+(1.5 if t==1 else .5)
    lo, hi = [(62.,68.),(63.,71.),(64.,73.)][t-1]
    g["threshold"] = round(bounded(previous+.55*rate*(target-previous),lo,hi),3)
    refresh_policy(g, t, records)
    return resp

POLICY = {"v":1, "recall1":.90, "precision3":.80, "mode":"previous_batches"}


def enable_policy(state):
    """Initialize before a new calibration. Never reset existing counts."""
    if "selection_policy" not in state:
        validate(state)
        state["selection_policy"] = POLICY.copy()
        state["gates"]["1"]["history"] = {}
        state["gates"]["3"]["history"] = {"total":0, **{str(i):[0,0] for i in range(72,86)}}
    validate(state)
    return state


def refresh_policy(g, t, records):
    """Carry only counts. Add one sealed, two-class batch at a time."""
    h = g.get("history")
    if h is None or t not in (1, 3):
        return
    if t == 1:
        for p, q, pred, y, reliability in records:
            if y:
                key = str(round(bounded(pred["score"], 50, 64)*1000))
                h[key] = h.get(key, 0)+1
        target = sum(h.values())//10
        for score in sorted(map(int, h)):
            target -= h[str(score)]
            if target < 0:
                g["threshold"] = score/1000
                return
    else:
        for p, q, pred, y, reliability in records:
            h["total"] += 1
            for c in range(72, 86):
                if pred["score"] >= c:
                    h[str(c)][y] += 1
        opts = []
        for c in range(72, 86):
            neg, pos = h[str(c)]
            n = neg+pos
            if n < max(20, .06*h["total"]):
                continue
            p, z = pos/n, 1.645
            lower = (p+z*z/(2*n)-z*sqrt(p*(1-p)/n+z*z/(4*n*n)))/(1+z*z/n)
            if p >= .80:
                g["threshold"] = float(c)
                return
            opts.append((lower, c))
        g["threshold"] = float(max(opts, key=lambda x:x[0])[1]) if opts else 75.


def check_history(g,t):
    h=g.get("history")
    if h is None:
        return
    def count(v):
        return type(v) is int and 0 <= v <= 100000000
    ok = type(h) is dict and t in (1,3)
    if ok and t == 1:
        ok = all(len(k)==5 and k.isascii() and k.isdigit() and 50000<=int(k)<=64000 and count(v)
                 for k,v in h.items())
    elif ok:
        ok = (set(h)=={"total", *map(str, range(72,86))} and count(h["total"]) and
              all(type(v) is list and len(v)==2 and all(count(n) for n in v) and sum(v)<=h["total"]
                  for key,v in h.items() if key!="total"))
    if ok and t == 3:
        ok = all(h[str(c)][i] >= h[str(c+1)][i] for i in (0,1) for c in range(72,85))
    require(ok, "旅行门槛历史计数有误")
