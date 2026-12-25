"""Local project CLI for 拾光选片. No remote requests, no in-place edits to source files."""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import io
import json
import os
import re
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import taste
import preset
import english_csv
from judging import (
    DECISIONS,
    DEFAULT_PROFILE,
    DIMENSIONS,
    GENRES,
    MODES,
    apply_reviews,
    audit,
    calculate,
    index,
    profile,
    require,
    string,
)

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "assets" / "gallery.html"


def dumps(x):
    return json.dumps(x, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def emit(data):
    print(dumps(data))


def unique(pairs):
    out = {}
    for k, v in pairs:
        require(k not in out, f"重复 JSON 字段 {k}")
        out[k] = v
    return out


def parse(s):
    return json.loads(s, object_pairs_hook=unique)


def read(p):
    return parse(Path(p).read_text(encoding="utf-8-sig"))


def entries(p):
    data = Path(p).read_text(encoding="utf-8-sig")
    if data.lstrip().startswith("["):
        return parse(data)
    return [parse(line) for line in data.splitlines() if line.strip()]


def is_link(p):
    return p.is_symlink() or getattr(p, "is_junction", lambda: False)()


def orthogonal(path, source):
    require(
        not path.is_relative_to(source) and not source.is_relative_to(path),
        "请使用与原片分离的目录，不能相互包含",
    )


def fresh(path, *others):
    p = Path(path).expanduser()
    require(not is_link(p) and not p.exists(), f"为避免覆盖，请选一个尚不存在的目录 {p}")
    p = p.resolve()
    for other in others:
        orthogonal(p, other)
    p.mkdir(parents=True, exist_ok=False)
    return p


def atomic(path, text):
    tmp = path.with_name("." + path.name + "-" + uuid.uuid4().hex)
    with tmp.open("x", encoding="utf-8", newline="") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def load(project):
    root = Path(project).expanduser().resolve(strict=True)
    path = root / "project.json"
    require(not is_link(path), "无法读取链接项目")
    data = read(path)
    require(data["version"] == 1 and re.fullmatch("[0-9a-f]{32}", data["projectId"]), "项目版本或标识不符")
    require(Path(data["source"]).is_absolute(), "原片目录无效")
    orthogonal(root, Path(data["source"]).resolve())
    require(len(index(data)) == len(data["photos"]), "项目编号重复")
    for row in data["photos"]:
        pid = row["id"]
        require(re.fullmatch("[a-f0-9]{10,64}", pid), "无效编号")
        if not row["error"]:
            require(
                row["thumb"] == f"thumbs/{pid}.jpg" and row["preview"] == f"previews/{pid}.jpg",
                "预览路径无效",
            )
    return root, data


def history(data):
    fields = ("projectId", "revision", "profile", "comparisons", "decisions", "feedback", "taste")
    summary = {k: data[k] for k in fields if k in data}
    summary["photos"] = [
        {
            k: p[k]
            for k in ("id", "group", "decision", "genre", "scores", "detail", "order", "role", "reason")
        }
        for p in data["photos"]
        if p["scores"]
    ]
    return summary


def commit(root, data, new=False):
    calculate(data)
    job = root / "project.json"
    require(not is_link(root / "history"), "历史目录不可为链接")
    lock = root / ".writing"
    with lock.open("x", encoding="utf-8") as f:
        f.write(str(os.getpid()))
    try:
        if not new:
            old = read(job)
            require(
                old["projectId"] == data["projectId"] and old["revision"] == data["revision"],
                "项目已由其他进程更新，请重新读取",
            )
            folder = root / "history"
            folder.mkdir(exist_ok=True)
            atomic(folder / f"{data['revision']:05d}.json", dumps(history(old)))
        data["revision"] += 1
        data["updated"] = datetime.now(UTC).isoformat()
        atomic(job, dumps(data))
        render(root, data)
    finally:
        lock.unlink()


def safe_cell(val):
    if isinstance(val, str) and val.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + val
    return val


def render(root, d, portable=False):
    public = {
        k: d[k]
        for k in (
            "version",
            "projectId",
            "revision",
            "title",
            "mode",
            "profile",
            "target",
            "dimensions",
            "demo",
            "photos",
        )
    }
    public["feedback"] = taste.prompt(d)
    # Keep local source paths, bytes and EXIF metadata out of the embedded dataset.
    public["photos"] = [
        {k: v for k, v in p.items() if k not in ("sha256", "file_bytes", "taken", "metrics", "sheet")}
        for p in d["photos"]
    ]
    if portable:
        # Keep large shoots as relative assets to avoid enormous HTML strings.
        files = {p[k] for p in d["photos"] if not p["error"] for k in ("preview", "thumb")}
        for name in files:
            path = root / name
            require(path.resolve(strict=True) == path and path.is_file(), "预览文件路径异常")
        require(
            sum((root / n).stat().st_size for n in files) <= 64 * 1024 * 1024,
            "预览超过 64 MiB，请保留常规 gallery.html 及 previews、thumbs 目录",
        )
        public["media"] = {
            n: "data:image/jpeg;base64," + base64.b64encode((root / n).read_bytes()).decode("ascii")
            for n in sorted(files)
        }
    blob = dumps(public).replace("&", r"\u0026").replace("<", r"\u003c").replace(">", r"\u003e")
    template = TEMPLATE.read_text(encoding="utf-8")
    require(template.count("__DATA_JSON__") == 1, "交互页模板需恰好一个数据位置")
    html = template.replace("__DATA_JSON__", blob)
    if portable:
        atomic(root / "portable.html", html)
        return
    # A spreadsheet is a snapshot of the latest project revision, not browser-only changes.
    buf = io.StringIO(newline="")
    out = csv.writer(buf)
    out.writerow(
        [
            "编号",
            "原相对路径",
            "题材",
            "相似组",
            "组内首选",
            "比较依据",
            "视觉建议",
            "人工决定",
            "当前结果",
            "基准分",
            "偏好分",
            "分数排名",
            *DIMENSIONS,
            "取舍理由",
            "复核尺度",
            "组图顺序",
            "作用",
            "读取错误",
            "完全相同编号",
            "我的最爱",
        ]
    )
    tr = {
        "keep": "入选",
        "review": "复核",
        "pass": "不选",
        "pending": "待评",
        "error": "读取失败",
        None: "",
    }
    for p in d["photos"]:
        out.writerow(
            [
                safe_cell(x)
                for x in [
                    p["id"],
                    p["path"],
                    p["genre"],
                    p["group"],
                    "是" if p["winner"] else "",
                    p["pk"],
                    tr[p["decision"]],
                    tr[p["manual"]],
                    tr[p["manual"] or p["decision"]],
                    p["base"],
                    p["score"],
                    p["rank"],
                    *(p["scores"] or [""] * 10),
                    p["reason"],
                    p["detail"],
                    p["order"],
                    p["role"],
                    p["error"],
                    p["exact"],
                    "是" if p["id"] in public["feedback"]["ids"] else "",
                ]
            ]
        )
    atomic(root / "report.csv", "\ufeff" + buf.getvalue())
    atomic(root / "report.en.csv", "\ufeff" + english_csv.translate(buf.getvalue(), "report"))
    atomic(root / "gallery.html", html)


def scan(args):
    import ingest

    src = Path(args.source).expanduser()
    require(not is_link(src), "原片输入不能是链接")
    src = src.resolve(strict=True)
    require(src.is_dir() or (src.is_file() and src.suffix.lower() in ingest.EXT), "输入应为照片或文件夹")
    require(args.target is None or args.target > 0, "目标需为正数")
    prof = profile(read(args.profile)) if args.profile else DEFAULT_PROFILE.copy()
    personal = not (args.profile or args.demo or args.no_taste)
    previous = preset.profile(read, taste.ledger(read)) if personal else {"rounds": 0, "genres": {}}
    title = string(args.title or src.name or "拾光选片", "标题", 140)
    brief = string(args.brief, "用途说明", 2000, True)
    root = fresh(args.project, src)
    rows = ingest.scan(src, root)
    require(rows, "没有发现支持的图片。请检查输入位置与文件类型")
    for p in rows:
        if "RAW" in p["kind"] and max(p["width"], p["height"]) < 640:
            p["kind"] += "（尺寸不足，需复核）"
        p.update(
            scores=None,
            score=None,
            base=None,
            weights=None,
            detail="",
            genre="",
            reason="",
            role="",
            order=None,
            decision="error" if p["error"] else "pending",
            originalGroup=p["group"],
        )
    data = {
        "version": 1,
        "projectId": uuid.uuid4().hex,
        "revision": 0,
        "source": str(src),
        "single": src.is_file(),
        "title": title,
        "modeKey": args.mode,
        "mode": MODES[args.mode],
        "dimensions": DIMENSIONS,
        "brief": brief,
        "target": args.target,
        "profile": prof,
        "taste": previous,
        "useTaste": personal,
        "feedback": {"ids": [], "note": ""},
        "decisions": {},
        "comparisons": {},
        "photos": rows,
        "demo": args.demo,
    }
    commit(root, data, True)
    emit(
        {
            "项目": str(root),
            "已参考最爱批次": previous["rounds"],
            "总览页数": len({p["sheet"] for p in rows if p["sheet"]}),
            "读取异常示例": [[p["path"], p["error"]] for p in rows if p["error"]][:5],
            **audit(data),
        }
    )


def queue(root, d, args):
    rows = d["photos"]
    if args.group:
        photos = [r for r in rows if r["group"] == args.group]
    elif args.sheet:
        photos = [r for r in rows if r["sheet"] == f"sheets/{args.sheet:04d}.jpg"]
    elif args.errors:
        photos = [r for r in rows if r["error"]]
    else:
        photos = [r for r in rows if not r["scores"] and not r["error"]]
    n = args.limit
    require(n > 0 and args.offset >= 0, "分页参数无效")
    emit(
        {
            "projectId": d["projectId"],
            "revision": d["revision"],
            "mode": d["mode"],
            "brief": d["brief"],
            "target": d["target"],
            "profile": d["profile"],
            "taste": d.get("taste", {"rounds": 0, "genres": {}}),
            "feedback": taste.prompt(d),
            "dimensions": DIMENSIONS,
            "genres": list(GENRES),
            "匹配总数": len(photos),
            "起点": args.offset,
            "目录": str(root),
        }
    )
    for p in photos[args.offset : args.offset + n]:
        emit(
            {
                k: v
                for k, v in p.items()
                if k
                in (
                    "id",
                    "path",
                    "group",
                    "exact",
                    "preview",
                    "sheet",
                    "width",
                    "height",
                    "metrics",
                    "kind",
                    "error",
                    "genre",
                    "scores",
                    "reason",
                    "detail",
                    "decision",
                    "pk",
                    "taken",
                    "manual",
                )
                and v is not None
                and v != ""
            }
        )


def original(d, p):
    source = Path(d["source"])
    base = source.parent if d["single"] else source
    name = PurePosixPath(p["path"])
    require(
        not name.is_absolute()
        and ".." not in name.parts
        and "\\" not in str(name)
        and ":" not in str(name),
        "原片相对路径非法",
    )
    photo = base / name
    require(
        not p["error"]
        and not is_link(photo)
        and photo.resolve(strict=True) == photo
        and photo.is_file()
        and photo.is_relative_to(base)
        and (not d["single"] or photo == source),
        "源文件失效或已迁移",
    )
    with photo.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == p["sha256"], f"源文件已更改 {name}，请重扫")
    return photo


def crop(root, d, args):
    import ingest

    require(32 <= args.size <= 4096, "边长请用 32–4096")
    p = index(d)[args.id]
    src = original(d, p)
    folder = root / "details"
    require(not is_link(folder), "局部图目录不能为链接")
    folder.mkdir(exist_ok=True)
    out = folder / (p["id"] + "-" + uuid.uuid4().hex[:10] + ".jpg")
    kind = ingest.crop(src, out, args.x, args.y, args.size)
    emit({"局部": str(out), "来源": kind, "编号": p["id"]})


def apply_choices(d, args):
    obj = read(args.json)
    require(
        type(obj) is dict and obj.get("version") == 1 and obj.get("projectId") == d["projectId"],
        "选择文件与项目不匹配，未导入",
    )
    if "revision" in obj and obj["revision"] != d["revision"]:
        require(
            args.allow_older and type(obj["revision"]) is int and obj["revision"] < d["revision"],
            "版本不同，请确认选择来源，应用旧记录需 --allow-older",
        )
    selected = obj["decisions"]
    require(type(selected) is dict, "decisions 必须是对象")
    photos = index(d)
    for key, decision in selected.items():
        require(key in photos and not photos[key]["error"] and decision in DECISIONS, f"无效人工决定 {key}")
    d.update(profile=profile(obj["profile"]), decisions=selected)


def learn(root, d, args):
    # The project is an inspectable snapshot. The separate local ledger supplies
    # future scans. Only explicit favorites ever enter it.
    with taste.writing() as dest:
        book = taste.ledger(read)
        before = dumps(book)
        feedback = taste.update(book, d, args, read)
        changed = before != dumps(book)
        current = preset.profile(read, book)
        snapshot = current if d.get("useTaste", True) else {"rounds": 0, "genres": {}}
        if changed or d.get("feedback") != feedback or d.get("taste") != snapshot:
            d.update(feedback=feedback, taste=snapshot)
            commit(root, d)
        if changed:
            atomic(dest, dumps(book))
    emit({"版本": d["revision"], "交互页": str(root / "gallery.html"),
          "偏好已变更": changed, "本批最爱": feedback["ids"], "偏好库": str(dest),
          "维度": DIMENSIONS, **current})


def selection(d, use):
    def chosen(p):
        if use == "manual":
            return p["manual"] == "keep"
        if use == "recommended":
            return p["decision"] == "keep" and p["manual"] in (None, "keep")
        return (p["manual"] or p["decision"]) == "keep"

    return [p for p in d["photos"] if chosen(p)]


def proof(root, d, args):
    """A fresh roll of selected frames, independent of source directory and page breaks."""
    import ingest

    if args.group:
        rows = [r for r in d["photos"] if not r["error"] and r["group"] == args.group]
    elif args.top:
        require(args.top > 0, "数量应为正数")
        rows = sorted((r for r in d["photos"] if r["rank"]), key=lambda r: r["rank"])[: args.top]
    else:
        rows = selection(d, args.use or "effective")
        rows.sort(key=lambda r: (r["order"] or float("inf"), r["rank"] or float("inf")))
    require(rows, "当前条件无候选照片")
    for row in rows:
        thumb = root / row["thumb"]
        require(thumb.resolve(strict=True) == thumb and thumb.is_file(), "缩略图失效")
    folder = f"proof-{d['revision']}-{uuid.uuid4().hex[:8]}"
    (root / folder).mkdir()
    views = [dict(p, badge=f"#{i:03d}") for i, p in enumerate(rows, 1)]
    ingest.sheets(views, root, folder)
    emit(
        {
            "目录": str(root / folder),
            "张数": len(views),
            "页数": (len(views) + 11) // 12,
            "版本": d["revision"],
        }
    )


def export(d, root, args):
    picks = selection(d, args.use)
    require(picks, "当前条件下没有入选项，未复制")
    # Complete preflight before the first copy. Never overwrite or fall back to a move.
    sources = [original(d, p) for p in picks]
    dest = fresh(args.dest, Path(d["source"]), root)
    done = []
    for p, source in zip(picks, sources):
        path = dest / p["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        require(path.resolve() == path and path.is_relative_to(dest), "导出路径越界")
        digest = hashlib.sha256()
        with source.open("rb") as inp, path.open("xb") as out:
            for block in iter(lambda: inp.read(1024 * 1024), b""):
                digest.update(block)
                out.write(block)
        require(digest.hexdigest() == p["sha256"], f"复制中原片变更，导出不完整 {path}")
        with path.open("rb") as f:
            require(hashlib.file_digest(f, "sha256").hexdigest() == p["sha256"], f"目标校验失败 {path}")
        done.append(p["id"])
    emit({"复制数": len(done), "目录": str(dest), "选择依据": args.use})


def travel(root, d, args):
    """Apply a snapshot without exposing future Eagle selections or changing project decisions."""
    import journey, ladder, scenes
    params = taste.location().with_name("travel-stars.json")
    calibrated = not args.baseline and d.get("useTaste", True) and not d["demo"]
    source = ("local" if params.is_file() else "preset") if calibrated else "baseline"
    if source == "local":
        state = read(params)
    elif source == "preset":
        state = preset.travel(read)
    else:
        state = journey.initial()
    legacy = "journey" not in state
    if legacy:
        ladder.validate(state)
        # Old personal weights have no learned scene terms. Keep the original gates and add neutral priors.
        defaults = journey.initial()
        for t, gate in state["gates"].items():
            defaults["gates"][t].update(gate)
        state = defaults
    journey.validate(state)
    extra = read(args.reviews) if args.reviews else {}
    context = read(args.context) if args.context else {}
    rows = [p for p in d["photos"] if p["scores"] and not p["error"]]
    valid = {p["id"] for p in rows}
    require(valid and type(extra) is dict and set(extra) <= valid, "请先完成视觉评分，并核对复评编号")
    for review in extra.values():
        require(type(review) is list and 1 <= len(review) <= 2 and
                all(type(x) is int and 1 <= x <= 9 for x in review), "每张复评应为一至两个 1–9 整数")
    records = []
    for p in rows:
        path = root / p["preview"]
        require(path.resolve(strict=True) == path and path.is_file(), "预览路径已失效")
        records.append(dict(id=p["id"], image=str(path), taken=p.get("taken"),
                            stream=str(PurePosixPath(p["path"]).parent)))
    visual = scenes.build(records)
    centers = journey.anchors(rows, visual)
    ctx = journey.describe(rows, visual, context)
    if args.scene_proof:
        import ingest
        indexed = {p["id"]:p for p in rows}
        views = [dict(indexed[pid],badge=s) for s,pid in sorted(centers.items())]
        for p in views:
            thumb = root / p["thumb"]
            require(thumb.resolve(strict=True)==thumb and thumb.is_file(), "缩略图已失效")
        folder = "travel-scenes-"+uuid.uuid4().hex[:10]
        (root/folder).mkdir()
        ingest.sheets(views, root, folder)
        atomic(root/folder/"anchors.json", dumps({"anchors":{v:"" for v in centers.values()}}))
        emit({"目录":str(root/folder), "场景":len(views), "已评":len(rows),
              "说明":"按画面填写 anchors.json 的角色字母。不确定的项可移除。再用 travel --context 运行。"})
        return
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(["编号","原相对路径","题材","建议星级（3表示至少三星）","初评余量","二星余量","三星余量",
                     "二星复评","三星复评","一星待复核","场景","场景样片编号","场景角色","角色依据","近似组",
                     "组内名次","组内张数","纪念价值估计","场景代表性","场景首选","一星场景加分","相册校正",
                     "复核依据","画面说明","同内容原片编号","接近并列"])
    counts = [0,0,0]
    reserve = copies = 0
    seen = {}
    scored, shortlisted = {}, {}
    for p in rows:
        pid = p["id"]
        q = ctx[pid]
        review = extra.get(pid,[])
        pred = []
        for t in (1,2,3):
            mark = review[t-2] if 2 <= t <= len(review)+1 else None
            pred.append(journey.predict(state["gates"][str(t)],t,dict(p,review=mark),q,d.get("taste",{})))
        stars = 0
        for result in pred:
            if not result["yes"]:
                break
            stars += 1
        scored[pid] = (pred, stars)
        if stars == 3:
            shortlisted.setdefault(q["scene"], set()).add(p.get("sha256") or pid)
    crowded = {s for s, pool in shortlisted.items() if len(pool) > 1}
    for p in rows:
        pid = p["id"]
        q = ctx[pid]
        review = extra.get(pid, [])
        pred, stars = scored[pid]
        note = q["note"]
        if stars == 3 and q["scene"] in crowded:
            note = "同场景有多张三星候选，请对比动作、表情与纪念意义。" + note
        digest = p.get("sha256") or pid
        duplicate = seen.get(digest,"")
        if duplicate:
            copies += 1
        else:
            seen[digest] = pid
            for j in range(stars):
                counts[j] += 1
            reserve += int(bool(pred[0]["reserve"]))
        writer.writerow([pid,safe_cell(p["path"]),p["genre"],stars,*(v["margin"] for v in pred),
                         *(review+["",""])[:2],"待复核" if pred[0]["reserve"] else "",q["scene"],q["anchor"],
                         journey.ROLES[q["role"]],"单张修正" if q["note"] else "场景看图" if q["manual"] else "题材估计",
                         q["group"],q["rank"],q["size"],q["memory"],q["represent"],"是" if q["lead"] else "",
                         pred[0]["gain"],q["shift"],"、".join(pred[0]["reserve"]),safe_cell(note),duplicate,"是" if q["close"] else ""])
    dest = root/"travel.csv"
    atomic(dest,"\ufeff"+buf.getvalue())
    atomic(root / "travel.en.csv", "\ufeff" + english_csv.translate(buf.getvalue(), "travel"))
    emit({"文件":str(dest),"已评":len(rows),"已用历史旅行权重":calibrated,"weights": source,
          "场景参数":"初始" if legacy or not calibrated else ("内嵌" if source == "preset" else "个人"),
          "至少1星":counts[0],"至少2星":counts[1],"至少3星":counts[2],"补充复评":len(extra),"一星待复核":reserve,
          "场景":len(centers),"场景看图数":len(context.get("anchors",{})),"单张修正数":len(context.get("photos",{})),
          "多帧近似组":len({q["group"] for q in ctx.values() if q["size"]>1}),"重复未计数":copies,"三星多选场景":len(crowded)})



def parser():
    cli = argparse.ArgumentParser(description="拾光选片 · 原片只读，视觉评审由 Codex 完成")
    sub = cli.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("scan", help="新建项目、缩略图、相似组和待评选片页")
    p.add_argument("source")
    p.add_argument("project")
    p.add_argument("--mode", choices=MODES, default="shoot")
    p.add_argument("--profile")
    p.add_argument("--no-taste", action="store_true", help="本批不带入历史最爱")
    p.add_argument("--title")
    p.add_argument("--target", type=int)
    p.add_argument("--brief", default="")
    p.add_argument("--demo", action="store_true")

    def command(key, help_text):
        p = sub.add_parser(key, help=help_text)
        p.add_argument("project")
        return p

    p = command("queue", "列出待评照片、指定页或指定组")
    select = p.add_mutually_exclusive_group()
    select.add_argument("--sheet", type=int)
    select.add_argument("--group")
    select.add_argument("--errors", action="store_true")
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--limit", type=int, default=12)
    p = command("proof", "生成跨页终选或组内候选总览")
    scope = p.add_mutually_exclusive_group()
    scope.add_argument("--use", choices=("manual", "effective", "recommended"))
    scope.add_argument("--group")
    scope.add_argument("--top", type=int)
    p = command("crop", "从指定文件提取原尺寸局部用于复核")
    p.add_argument("id")
    p.add_argument("x", type=float)
    p.add_argument("y", type=float)
    p.add_argument("--size", type=int, default=720)
    p = command("review", "分批录入视觉评分、理由与组内 PK")
    p.add_argument("json")
    p.add_argument("--replace", action="store_true")
    p = command("apply", "导入选片页的完整人工决定及偏好")
    p.add_argument("json")
    p.add_argument("--allow-older", action="store_true")
    p = command("profile", "仅导入可跨项目复用的偏好文件")
    p.add_argument("json")
    p = command("learn", "按本批 1–10 张最爱更新跨项目偏好，同批重选替换旧记录")
    choice = p.add_mutually_exclusive_group(required=True)
    choice.add_argument("--ids", nargs="+", help="一个或多个项目内的照片编号")
    choice.add_argument("--file", help="本项目最爱反馈 JSON")
    p.add_argument("--note", help="用户说明，最多 300 字")
    p.add_argument("--focus", nargs=2, metavar=("GENRE", "DIMENSION"), action="append", default=[],
                   help="用户明确指出的胜出维度，按题材取代本轮原分推断。须有备注，可重复")
    p.add_argument("--evidence", nargs=2, metavar=("ID", "TEXT"), action="append", default=[],
                   help="可见差异，和用户说明分开保存。可重复")
    command("unlearn", "撤销本项目整轮反馈，保留原评分及人工标记")
    p = sub.add_parser("taste", help="查看各题材的学习倍率与近期对比样例")
    p.add_argument("--genre", choices=GENRES)
    p = command("check", "检查进度、未解决的比较和目标差额")
    p.add_argument("--strict", action="store_true")
    command("portable", "为小项目生成内嵌预览的独立 HTML 快照")
    command("render", "按项目重新生成交互页与 CSV")
    p = command("travel", "依次预测旅行照片的 1、2、3 星，写入中英文 CSV")
    p.add_argument('--scene-proof',action='store_true',help='生成旅行场景代表图和角色模板，不写分级结果')
    p.add_argument('--context',help='可选场景角色和单张纪念线索 JSON')
    p.add_argument("--reviews", help="可选的二星、三星视觉复评 JSON")
    p.add_argument("--baseline", action="store_true", help="跳过历史旅行权重，使用初始分级参数")
    p = command("export", "仅在明确要求时复制原片到新目录，默认仅人工保留项")
    p.add_argument("dest")
    p.add_argument("--use", choices=("manual", "effective", "recommended"), default="manual")
    return cli


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = parser().parse_args()
    if args.cmd == "scan":
        return scan(args)
    if args.cmd == "taste":
        return emit({"维度": DIMENSIONS, **preset.profile(read, taste.ledger(read), True, args.genre)})
    root, d = load(args.project)
    if args.cmd == "travel":
        return travel(root, d, args)
    if args.cmd in ("learn", "unlearn"):
        return learn(root, d, args)
    if args.cmd == "queue":
        return queue(root, d, args)
    if args.cmd == "proof":
        return proof(root, d, args)
    if args.cmd == "crop":
        return crop(root, d, args)
    if args.cmd == "export":
        return export(d, root, args)
    if args.cmd == "portable":
        calculate(d)
        render(root, d, True)
        return emit({"快照": str(root / "portable.html"), "版本": d["revision"]})
    if args.cmd == "render":
        calculate(d)
        render(root, d)
    elif args.cmd == "review":
        apply_reviews(d, entries(args.json), args.replace)
        commit(root, d)
    elif args.cmd == "apply":
        apply_choices(d, args)
        commit(root, d)
    elif args.cmd == "profile":
        d["profile"] = profile(read(args.json))
        commit(root, d)
    summary = audit(d)
    emit({"版本": d["revision"], "交互页": str(root / "gallery.html"),
          "feedback": taste.prompt(d), **summary})
    if args.cmd == "check" and args.strict and (summary["提示"] or summary["读取失败"]):
        return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError, ImportError, OverflowError) as exc:
        print(f"未完成 · {exc}", file=sys.stderr)
        sys.exit(1)
