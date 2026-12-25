"""Small, local ledger of explicit favorites. No photo files or source paths."""

import hashlib
import math
import os
import re
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path
from statistics import fmean

from judging import DECISIONS, DIMENSIONS, GENRES, require, string


def location():
    codex = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    return Path(os.environ.get("PHOTO_CULL_HOME") or codex / "photo-cull").expanduser() / "taste.json"


@contextmanager
def writing():
    path = location()
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_suffix(".lock")
    with lock.open("x", encoding="utf-8") as out:
        out.write(str(os.getpid()))
    try:
        yield path
    finally:
        lock.unlink()


def ledger(read):
    path = location()
    require(not path.is_symlink(), "偏好记录不能是链接")
    if not path.exists():
        return {"version": 1, "batches": {}}
    obj = read(path)
    require(type(obj) is dict and obj.get("version") == 1 and type(obj.get("batches")) is dict,
            "未知的偏好记录格式，未覆盖。可用 --no-taste 暂停读取")
    for key, batch in obj["batches"].items():
        require(re.fullmatch(r"[0-9a-f]{32}", key) and type(batch) is dict, "偏好记录格式有误")
        for genre, record in batch["genres"].items():
            vec = record["contrast"]
            require(genre in GENRES and (vec is None or (
                type(vec) is list and len(vec) == len(DIMENSIONS)
                and all(type(x) in (int, float) and -1 <= x <= 1 for x in vec)
            )), "偏好记录题材或维度有误")
    return obj


def usable(d):
    return {p["id"]: p for p in d["photos"]
            if not p["error"] and p["scores"] and p["decision"] in DECISIONS}


def prompt(d):
    size = len({p["sha256"] for p in usable(d).values()})
    return {
        "limit": min(size, 10),
        "suggested": min(10, math.ceil(size / 50)),
        "ids": d.get("feedback", {}).get("ids", []),
        "note": d.get("feedback", {}).get("note", ""),
        "rounds": d.get("taste", {}).get("rounds", 0),
        "genres": d.get("taste", {}).get("genres", {}),
    }


def choices(d, args, read):
    if args.file:
        require(args.note is None, "文件已含备注，不能同时传入 --note")
        raw = read(args.file)
        require(type(raw) is dict and set(raw) == {"version", "kind", "projectId", "revision", "ids", "note"}
                and type(raw["version"]) is int and raw["version"] == 1
                and raw["kind"] == "photo-cull-favorites" and raw["projectId"] == d["projectId"],
                "请使用当前项目的最爱反馈文件，普通人工标记不用于学习")
        require(type(raw["revision"]) is int and raw["revision"] == d["revision"],
                "反馈版本不同，请刷新选片页后确认，或按当前项目编号重新提交")
        ids, note = raw["ids"], raw["note"]
    else:
        ids, note = args.ids, args.note or ""
    photos = usable(d)
    require(type(ids) is list and 1 <= len(ids) <= 10, "本次请明确指定 1–10 张最爱")
    require(all(type(i) is str and i in photos for i in ids), "最爱中包含未知、未评或不可读照片")
    require(len({photos[i]["sha256"] for i in ids}) == len(ids), "完全相同的照片只选一张")
    evidence = {}
    for pid, text in args.evidence:
        require(pid in ids and pid not in evidence, "画面观察必须对应一张最爱且不能重复")
        evidence[pid] = string(text, "画面观察", 200)
    return {"ids": sorted(ids), "note": string(note, "喜欢的理由", 300, True)}, evidence


def contrast(positives, peers):
    # Center within a comparison so selecting a uniformly stronger or weaker
    # photo does not change every weight. Do not interpret nonpicks as rejects.
    def mean(rows):
        return [fmean(col) for col in zip(*(p["scores"] for p in rows))]

    delta = [a - b for a, b in zip(mean(positives), mean(peers))]
    if max(delta) <= 0:  # No dimension supports this choice. Keep the visual example only.
        return None
    center = fmean(delta)
    scale = max(2, max(abs(x - center) for x in delta))
    return [(x - center) / scale for x in delta]


def batch(d, feedback, evidence, focus):
    rows = usable(d)
    selected = {rows[i]["sha256"]: rows[i] for i in feedback["ids"]}
    unique = {p["sha256"]: p for p in reversed(list(rows.values()))}
    unique.update(selected)
    genres = defaultdict(list)
    for p in unique.values():
        genres[p["genre"]].append(p)
    result = {}
    for genre, photos in genres.items():
        liked = [p for p in photos if p["sha256"] in selected]
        if not liked:
            continue
        rest = [p for p in photos if p["sha256"] not in selected]
        # One burst is one observation even when several frames were starred.
        sets = defaultdict(list)
        for p in liked:
            sets[p["group"]].append(p)
        contrasts = []
        for group, picks in sets.items():
            if rest:
                peers = [p for p in rest if group and p["group"] == group]
                delta = contrast(picks, peers or rest)
                if delta is not None:
                    contrasts.append(delta)
        result[genre] = {
            "count": len(liked),
            "contrast": [round(fmean(col), 6) for col in zip(*contrasts)] if contrasts else None,
            "observations": [evidence[p["id"]] for p in liked if p["id"] in evidence],
        }
        if genre in focus:
            # A user's comparison can contradict the original visual marks.
            # Split one vote across the named dimensions and drop the proxy.
            require(rest, "明确胜出维度需要同题材的其他照片作参照")
            names = focus[genre]
            result[genre]["focus"] = [dim for dim in DIMENSIONS if dim in names]
            result[genre]["contrast"] = [1 / len(names) if dim in names else 0 for dim in DIMENSIONS]
    require(focus.keys() <= result.keys(), "胜出维度的题材必须对应本批最爱")
    fingerprint = hashlib.sha256("".join(sorted(unique)).encode("ascii")).hexdigest()
    return {"batch": fingerprint, **feedback, "genres": result}


def update(book, d, args, read):
    batches = book["batches"]
    key = d["projectId"]
    if args.cmd == "unlearn":
        batches.pop(key, None)
        return {"ids": [], "note": ""}
    require(not d["demo"], "演示项目不加入个人偏好")
    require(not any(not p["error"] and not p["scores"] for p in d["photos"]), "先完成所有可读照片的评审")
    feedback, evidence = choices(d, args, read)
    old = batches.get(key, {})
    if not args.file and args.note is None and old.get("ids") == feedback["ids"]:
        feedback["note"] = old["note"]
    focus = defaultdict(set)
    for genre, dim in args.focus:
        require(feedback["note"], "请用备注保留用户明确说明的比较理由")
        require(genre in GENRES and dim in DIMENSIONS, "请使用有效题材和十维名称")
        require(dim not in focus[genre], "胜出维度重复")
        focus[genre].add(dim)
    if old.get("ids") == feedback["ids"] and old.get("note") == feedback["note"]:
        for genre, record in old["genres"].items():
            if record.get("focus") and genre not in focus:
                focus[genre] = set(record["focus"])
    item = batch(d, feedback, evidence, focus)
    if old.get("ids") == feedback["ids"] and not evidence:
        for name, record in item["genres"].items():
            if name in old["genres"]:
                record["observations"] = old["genres"][name]["observations"]
    if item == old:
        return feedback
    # A rescan of the identical set must not turn one shoot into multiple votes.
    for other, record in list(batches.items()):
        if other == key or record["batch"] == item["batch"]:
            del batches[other]
    batches[key] = item
    return feedback


def snapshot(book, examples=False, genre=None):
    records = defaultdict(list)
    for item in book["batches"].values():
        for label, rec in item["genres"].items():
            if genre is None or genre == label:
                records[label].append((rec, item["note"]))
    genres = {}
    for label, rounds in records.items():
        vectors = [r["contrast"] for r, _ in rounds if r["contrast"] is not None]
        # Four neutral pseudo-batches limit a single vote to +/-7%. Factors
        # converge to [0.65, 1.35]. Recompute from scratch on edits and undo.
        factors = [round(1 + 0.35 * sum(v[i] for v in vectors) / (4 + len(vectors)), 5)
                   for i in range(len(DIMENSIONS))]
        info = {"rounds": len(rounds), "samples": sum(r["count"] for r, _ in rounds),
                "comparisons": len(vectors), "factors": factors}
        if examples:
            info["examples"] = [
                {"用户备注": note, "画面观察": r["observations"], "用户指出的胜出维度": r.get("focus", [])}
                for r, note in reversed(rounds) if note or r["observations"]
            ][:4]
        genres[label] = info
    return {"rounds": len(book["batches"]), "genres": genres}
