"""Localize generated CSV fields while preserving user text and spreadsheet escaping."""

import csv
import io
import re
from collections import defaultdict


HEADINGS = {
    "编号": "ID", "原相对路径": "Source relative path", "题材": "Genre",
    "相似组": "Similarity group", "组内首选": "Group pick", "比较依据": "Comparison",
    "视觉建议": "Recommendation", "人工决定": "Manual decision", "当前结果": "Current result",
    "基准分": "Base score", "偏好分": "Preference score", "分数排名": "Score rank",
    "主体表达": "Subject", "瞬间与姿态": "Timing and pose", "构图与边缘": "Composition and edges",
    "光影层次": "Light and shadow", "色彩与影调": "Color and tone", "焦点与动感": "Focus and motion",
    "背景与空间": "Background and space", "情绪与叙事": "Emotion and storytelling",
    "独特性": "Originality", "用途适配": "Fit for purpose",
    "取舍理由": "Rationale", "复核尺度": "Review scale", "组图顺序": "Series order",
    "作用": "Series role", "读取错误": "Read error", "完全相同编号": "Duplicate of ID",
    "我的最爱": "Favorite",
    "建议星级（3表示至少三星）": "Suggested stars (3 = 3+)",
    "初评余量": "1-star margin", "二星余量": "2-star margin", "三星余量": "3-star margin",
    "二星复评": "2-star reassessment", "三星复评": "3-star reassessment",
    "一星待复核": "1-star review flag", "场景": "Scene", "场景样片编号": "Scene reference ID",
    "场景角色": "Scene role", "角色依据": "Role source", "近似组": "Similarity group",
    "组内名次": "Group rank", "组内张数": "Group size", "纪念价值估计": "Estimated memory value",
    "场景代表性": "Scene representativeness", "场景首选": "Scene pick",
    "一星场景加分": "1-star scene adjustment", "相册校正": "Album adjustment",
    "复核依据": "Review triggers", "画面说明": "Visual notes",
    "同内容原片编号": "Duplicate of ID", "接近并列": "Near tie",
}

GENRES = {
    "人像": "Portrait", "家庭纪实": "Family documentary", "街头人文": "Street and culture",
    "旅行": "Travel", "风光": "Landscape", "建筑": "Architecture", "体育动作": "Sports and action",
    "野生动物": "Wildlife", "宠物": "Pets", "婚礼活动": "Weddings and events", "演出": "Performance",
    "静物美食": "Still life and food", "微距": "Macro", "夜景星空": "Night and astrophotography",
    "综合": "General",
}
DECISIONS = {"入选": "Keep", "复核": "Review", "不选": "Pass", "待评": "Pending", "读取失败": "Read error"}
SCALES = {"总览": "Contact sheet", "预览": "Preview", "原图": "Original", "局部": "Crop", "内嵌预览": "Embedded preview"}
ROLES = {
    "出发与交通": "Departure and transit", "地标与地方特征": "Landmarks and local features",
    "人物与地点": "People and place", "人物与互动": "People and interactions",
    "活动与表演": "Events and performances", "饮食展品与细节": "Food, exhibits and details",
    "自然与动物": "Nature and animals", "普通场景": "General scene", "资料或不可用": "Reference or unusable",
}
TRIGGERS = {
    "门槛附近": "Near threshold", "场景代表": "Scene representative",
    "近似组首选": "Group pick", "近似组前两名接近": "Top two nearly tied", "纪念线索": "Memory cues",
}
ERRORS = {
    "不是普通照片文件": "Not a regular photo file",
    "未安装可选依赖 rawpy，RAW 待复核": "Install rawpy to review this RAW file",
    "RAW 内嵌预览格式不支持": "Unsupported embedded RAW preview format",
    "未安装可选依赖 pillow-heif，HEIF 待复核": "Install pillow-heif to review this HEIF file",
    "扫描期间源文件发生变化，需重新扫描": "Source file changed during scanning. Scan again.",
}
NOTICE = "同场景有多张三星候选，请对比动作、表情与纪念意义。"
YES = {"是": "Yes"}
FIELDS = {
    "题材": GENRES, "视觉建议": DECISIONS, "人工决定": DECISIONS, "当前结果": DECISIONS,
    "复核尺度": SCALES, "组内首选": YES, "我的最爱": YES, "场景首选": YES, "接近并列": YES,
    "一星待复核": {"待复核": "Review"}, "场景角色": ROLES,
    "角色依据": {"单张修正": "Individual override", "场景看图": "Scene review", "题材估计": "Genre estimate"},
}


def _field(name, value, generated_notice):
    if name in FIELDS:
        return FIELDS[name].get(value, value)
    if name == "比较依据" and value.startswith("首选 "):
        prefix, sep, reason = value.partition(" ｜ ")
        if sep:
            return prefix.replace("首选 ", "Pick ", 1).replace(" · 备选 ", " · Alternate ", 1) + " | " + reason
    if name == "读取错误" and value.startswith("ValueError: "):
        message = value.removeprefix("ValueError: ")
        match = re.fullmatch(r"RAW 内嵌预览不可用，待复核（(\w+)）", message)
        if match:
            return f"ValueError: Embedded RAW preview unavailable ({match[1]}). Review manually."
        return "ValueError: " + ERRORS.get(message, message)
    if name == "复核依据":
        return ", ".join(TRIGGERS.get(flag, flag) for flag in value.split("、"))
    if name == "画面说明" and generated_notice and value.startswith(NOTICE):
        note = value[len(NOTICE):]
        return "Multiple 3-star candidates in this scene. Compare action, expression and memory value." + (
            " " + note if note else ""
        )
    return value


def translate(text, mode):
    """Convert the output of cull.render or cull.travel to English without adding a BOM."""
    if mode not in ("report", "travel"):
        raise ValueError("Expected report or travel")
    rows = csv.reader(io.StringIO(text, newline=""))
    headings = next(rows, [])
    marker = "视觉建议" if mode == "report" else "一星待复核"
    if marker not in headings:
        raise ValueError(f"Unexpected {mode} CSV header")
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([HEADINGS[key] for key in headings])
    # The note can start with the same words as a generated notice. Mirror
    # cull.travel's per-scene check before changing any part of this field.
    candidates = defaultdict(set)
    if mode == "travel" and NOTICE in text:
        for row in csv.DictReader(io.StringIO(text, newline="")):
            if row["建议星级（3表示至少三星）"] == "3":
                candidates[row["场景"]].add(row["同内容原片编号"] or row["编号"])
        stars, scene = headings.index("建议星级（3表示至少三星）"), headings.index("场景")
    for row in rows:
        notice = bool(candidates) and row[stars] == "3" and len(candidates[row[scene]]) > 1
        writer.writerow([_field(key, val, notice) for key, val in zip(headings, row, strict=True)])
    return output.getvalue()
