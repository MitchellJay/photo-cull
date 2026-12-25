"""Scoring policy. Only a visual reviewer supplies semantic evidence and decisions."""

import math
import re
from collections import Counter, defaultdict

DIMENSIONS = [
    "主体表达",
    "瞬间与姿态",
    "构图与边缘",
    "光影层次",
    "色彩与影调",
    "焦点与动感",
    "背景与空间",
    "情绪与叙事",
    "独特性",
    "用途适配",
]
# Relative weights in DIMENSIONS order. Mode and personal preferences remain separate.
GENRES = {
    "人像": [14, 17, 11, 12, 8, 12, 9, 9, 4, 4],
    "家庭纪实": [11, 19, 8, 8, 7, 9, 7, 19, 6, 6],
    "街头人文": [10, 16, 13, 9, 6, 7, 10, 14, 10, 5],
    "旅行": [10, 10, 13, 10, 9, 8, 11, 13, 8, 8],
    "风光": [9, 8, 17, 16, 11, 9, 13, 6, 7, 4],
    "建筑": [11, 5, 20, 14, 9, 11, 15, 4, 6, 5],
    "体育动作": [12, 23, 10, 7, 5, 17, 7, 9, 5, 5],
    "野生动物": [14, 18, 11, 9, 6, 16, 9, 7, 6, 4],
    "宠物": [15, 18, 10, 9, 8, 12, 8, 10, 5, 5],
    "婚礼活动": [11, 18, 9, 9, 6, 10, 7, 16, 5, 9],
    "演出": [12, 19, 10, 13, 8, 10, 6, 12, 6, 4],
    "静物美食": [15, 5, 14, 14, 13, 11, 12, 4, 5, 7],
    "微距": [13, 8, 13, 11, 9, 19, 13, 4, 6, 4],
    "夜景星空": [10, 9, 14, 16, 10, 13, 10, 6, 7, 5],
    "综合": [12, 12, 12, 11, 8, 11, 9, 10, 8, 7],
}
MODES = {"shoot": "原片初选", "edited": "成片精选", "series": "主题组图"}
MULTIPLIERS = {
    "shoot": [1, 1.15, 1, 1, 0.85, 1.2, 1, 1, 0.9, 0.9],
    "edited": [1, 1, 1.1, 1.1, 1.2, 0.85, 1, 1, 1.25, 1],
    "series": [1, 1, 1, 1, 1, 0.85, 1, 1.25, 1.2, 2.1],
}
SCALES = ("总览", "预览", "原图", "局部", "内嵌预览")
DECISIONS = ("keep", "review", "pass")
DEFAULT_PROFILE = {"name": "均衡", "notes": "", "factors": [1.0] * 10}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def string(value, label, maximum, empty=False):
    require(
        isinstance(value, str)
        and (empty or value.strip())
        and len(value) <= maximum
        and not any(ord(c) < 32 and c not in "\n\t\r" for c in value),
        f"{label} 必须是{'可留空的' if empty else '非空'}文本，最长 {maximum} 字",
    )
    return value.strip()


def profile(obj):
    require(
        type(obj) is dict and set(obj) == {"name", "notes", "factors"}, "偏好字段应为 name, notes, factors"
    )
    f = obj["factors"]
    require(
        type(f) is list and len(f) == 10 and all(type(x) in (int, float) and 0.25 <= x <= 2 for x in f),
        "factors 需要 10 个 0.25 到 2 的系数",
    )
    return {
        "name": string(obj["name"], "偏好名", 64),
        "notes": string(obj["notes"], "偏好备注", 2000, True),
        "factors": f,
    }


def index(project):
    return {p["id"]: p for p in project["photos"]}


def review(row, item):
    fields = {"id", "genre", "scores", "decision", "reason", "detail"}
    require(
        fields <= item.keys() <= fields | {"role", "order", "group"},
        "评审字段缺少或多余，应为 id, genre, scores, decision, reason, detail，可选 group, role, order",
    )
    require(not row["error"], "无法读取的照片不能评分")
    require(
        isinstance(item["genre"], str) and item["genre"] in GENRES, "未知题材。可选 " + "、".join(GENRES)
    )
    scores = item["scores"]
    require(
        type(scores) is list and len(scores) == 10 and all(type(n) is int and 0 <= n <= 10 for n in scores),
        "scores 需要十个 0–10 整数",
    )
    require(item["decision"] in DECISIONS, "decision 应为 keep / review / pass")
    require(item["detail"] in SCALES, "detail 可选 " + "、".join(SCALES))
    if item["detail"] == "总览":
        require(item["decision"] != "keep", "精选必须放大复核，不能只看总览")
    if "RAW" in row["kind"].upper() and "预览" in row["kind"]:
        if max(row["width"], row["height"]) < 640:
            require(item["decision"] == "review", "RAW 内嵌图过小，需标 review 并在理由说明限制")
        require(item["detail"] in ("总览", "内嵌预览"), "RAW 内嵌预览不能标记为原图或原生局部")
    pos = item.get("order")
    require(
        pos is None or (type(pos) is int and pos > 0 and item["decision"] == "keep"), "order 限入选项正整数"
    )
    group = item.get("group", row["group"])
    require(
        isinstance(group, str) and re.fullmatch(r"[\w-]{0,40}", group),
        "组号可留空或用字母、数字、汉字及 -_",
    )
    row.update(
        genre=item["genre"],
        scores=scores,
        decision=item["decision"],
        group=group,
        reason=string(item["reason"], "理由", 1000),
        detail=item["detail"],
        role=string(item.get("role", ""), "组图作用", 200, True),
        order=pos,
    )


def groups(project):
    result = defaultdict(list)
    for row in project["photos"]:
        if row["group"] and not row["error"]:
            result[row["group"]].append(row)
    return {g: v for g, v in result.items() if len(v) > 1}


def apply_reviews(project, items, replace=False):
    rows = index(project)
    seen = set()
    comparisons = []
    touched = set()
    for i, item in enumerate(items, 1):
        require(type(item) is dict, f"第 {i} 条不是 JSON 对象")
        if "winner" in item:
            comparisons.append(item)
            continue
        key = item.get("id")
        require(type(key) is str and key in rows and key not in seen, f"第 {i} 条 id 未知或重复 {key}")
        row = rows[key]
        require(replace or row["scores"] is None, f"{key} 已有评审，更正用 --replace")
        before = row["group"]
        try:
            review(row, item)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{key} {exc}") from exc
        seen.add(key)
        touched.update([before, row["group"]])
    # A comparison is valid only against the exact set that the reviewer saw.
    for g in touched:
        project["comparisons"].pop(g, None)
    grouped = groups(project)
    changed = set()
    for obj in comparisons:
        require(
            {"group", "winner", "why"} <= obj.keys() <= {"group", "winner", "why", "second"},
            "PK 需要 group, winner, why，可选 second",
        )
        g = obj["group"]
        require(type(g) is str and g in grouped and g not in changed, f"无效或重复组 {g}")
        require(replace or g not in project["comparisons"], f"{g} 已有 PK，更正用 --replace")
        members = grouped[g]
        ids = [r["id"] for r in members]
        require(all(r["scores"] for r in members), f"{g} 仍有未评照片")
        require(
            obj["winner"] in ids
            and (obj.get("second") is None or (obj["second"] in ids and obj["second"] != obj["winner"])),
            f"{g} 主选或备选编号不正确",
        )
        if any(r["decision"] == "keep" for r in members):
            require(rows[obj["winner"]]["decision"] == "keep", f"{g} 已有精选，首选也应为精选")
        project["comparisons"][g] = {
            "winner": obj["winner"],
            "second": obj.get("second"),
            "why": string(obj["why"], "相似组理由", 1000),
        }
        changed.add(g)
    require(bool(seen or changed), "没有评审行")
    return len(seen), len(changed)


def score(values, weights, factors):
    adjusted = [w * f for w, f in zip(weights, factors)]
    value = 10 * sum(a * b for a, b in zip(values, adjusted)) / sum(adjusted)
    return math.floor(value * 10 + 0.5 + 1e-9) / 10


def calculate(project):
    mult = MULTIPLIERS[project["modeKey"]]
    factors = project["profile"]["factors"]
    learned = project.get("taste", {}).get("genres", {})
    for p in project["photos"]:
        p.update(manual=project["decisions"].get(p["id"]), rank=None, pk="", winner=False)
        c = project["comparisons"].get(p["group"])
        if c:
            p.update(
                winner=(p["id"] == c["winner"]),
                pk="首选 "
                + c["winner"]
                + (" · 备选 " + c["second"] if c["second"] else "")
                + " ｜ "
                + c["why"],
            )
        if p["scores"]:
            w = [round(a * b, 3) for a, b in zip(GENRES[p["genre"]], mult)]
            personal = learned.get(p["genre"], {}).get("factors", [1] * 10)
            effective = [round(a * b, 6) for a, b in zip(w, personal)]
            p.update(
                weights=effective,
                base=score(p["scores"], w, [1] * 10),
                score=score(p["scores"], effective, factors),
            )
    scored = [p for p in project["photos"] if p["scores"]]
    for i, p in enumerate(sorted(scored, key=lambda p: (-p["score"], p["path"])), 1):
        p["rank"] = i


def audit(project):
    rows = project["photos"]
    counts = Counter(r["decision"] for r in rows)
    selected = [r for r in rows if r["decision"] == "keep"]
    unresolved = sorted(set(groups(project)) - set(project["comparisons"]))
    warnings = []
    if counts["pending"]:
        warnings.append("还有未评照片")
    if not any(p["scores"] for p in rows):
        warnings.append("没有完成视觉评审的照片")
    if unresolved:
        warnings.append("还有待复核的相似组")
    if project["target"] and len(selected) != project["target"]:
        warnings.append("推荐张数与目标不同，请说明差额，勿为凑数升档")
    if (
        project["modeKey"] == "series"
        and selected
        and (
            not all(r["role"] for r in selected)
            or {r["order"] for r in selected} != set(range(1, len(selected) + 1))
        )
    ):
        warnings.append("组图入选项缺少作用说明或连续顺序")
    return {
        "总数": len(rows),
        "已评": sum(bool(p["scores"]) for p in rows),
        "推荐": counts["keep"],
        "备选复核": counts["review"],
        "不选": counts["pass"],
        "待评": counts["pending"],
        "读取失败": counts["error"],
        "人工标记": len(project["decisions"]),
        "当前保留": sum((r["manual"] or r["decision"]) == "keep" for r in rows),
        "待比较组": unresolved,
        "提示": warnings,
    }
