"""Local scene and near-frame estimates from upright previews, independent of ratings."""
from __future__ import annotations

from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from math import dist, sqrt
from os import cpu_count

from PIL import Image, ImageFilter, ImageStat


def _unit(x):
    return max(0., min(1., x))


def _time(value):
    if not value:
        return None
    try:
        # EXIF has no zone. Compare local wall times without a host timezone conversion.
        dt = datetime.fromisoformat(value[:10].replace(":", "-") + value[10:])
        return dt.toordinal() * 86400 + dt.hour * 3600 + dt.minute * 60 + dt.second
    except (ValueError, TypeError, AttributeError):
        return None


@dataclass(slots=True)
class _Frame:
    pid: str
    stream: str
    taken: int | None
    ratio: float
    gradient: int
    grid: bytes
    palette: bytes
    visual: float
    flat: bool


def _frame(row):
    with Image.open(row["image"]) as im:
        ratio = im.width / im.height
        im.draft("RGB", (150, 150))
        tile = im.convert("RGB").resize((176, 176), Image.Resampling.BILINEAR)
    gray = tile.convert("L")
    stats = ImageStat.Stat(gray)
    contrast = stats.stddev[0]
    histogram = gray.histogram()
    clipped = (sum(histogram[:5]) + sum(histogram[251:])) / (176 * 176)
    lap = gray.filter(ImageFilter.Kernel((3, 3), (0, 1, 0, 1, -4, 1, 0, 1, 0), scale=4, offset=128))
    detail = 4 * ImageStat.Stat(lap.crop((1, 1, 175, 175))).stddev[0]
    flat = contrast < 5 or clipped >= .98
    visual = 0. if flat else (.55 * detail / (detail + 10) + .25 * _unit(contrast / 58) +
                              .2 * (1 - min(1., 2 * clipped)))
    pixels = gray.resize((9, 9), Image.Resampling.BILINEAR).tobytes()
    bits = 0
    for i in range(72):
        if i % 9 != 8:
            bits = (bits << 2) | ((pixels[i] > pixels[i+1]+2) << 1) | (pixels[i] > pixels[i+9]+2)
    grid = tile.resize((5, 5), Image.Resampling.BILINEAR).tobytes()
    # Marginal quantiles are insensitive to small camera movements, unlike a pixel grid.
    palette = b"".join(bytes(sorted(grid[k::3])) for k in range(3))
    return _Frame(row["id"], row.get("stream") or "", _time(row.get("taken")),
                  ratio, bits, grid, palette, visual, flat)


def _distance(a, b):
    # 0 is identical. Low-frequency spatial structure + orientation + colour distribution.
    d = (a.gradient ^ b.gradient).bit_count()
    return (.38 * d / 60 + .38 * dist(a.grid, b.grid) / (sqrt(75) * 62) +
            .24 * dist(a.palette, b.palette) / (sqrt(75) * 45))


def _limit(a, b, gap):
    """Largest scene and near-group distances allowed from the fixed leader."""
    if a.flat or b.flat:
        return 0., 0.
    if a.taken is None or b.taken is None:
        if a.stream != b.stream or gap > 15:
            return .10, .10
        return (.56, .31) if gap <= 5 else (.44, .24)
    elapsed = abs(a.taken - b.taken)
    if elapsed > 300:
        return 0., 0.
    if a.stream != b.stream:
        return (.44, .22) if elapsed <= 35 else (.20, .13)
    if elapsed <= 16:
        return .81, .40
    if elapsed <= 60:
        return .71, .35
    if elapsed <= 150:
        return .60, .31
    return .46, .24


def _cluster(frames, indices, near=False):
    """Temporal candidates plus a bounded hash lookup for out-of-order copies."""
    recent = deque(maxlen=28)
    local = defaultdict(lambda: deque(maxlen=12))
    buckets = defaultdict(lambda: deque(maxlen=8))
    clusters = {}
    for i in indices:
        a = frames[i]
        keys = [(k, (a.gradient >> (16 * k)) & 65535) for k in range(8)]
        pool = set(recent)
        pool.update(local[a.stream])
        for key in keys:
            pool.update(buckets.get(key, ()))
        best = (1., i)
        if not a.flat:
            for j in pool:
                b = frames[j]
                threshold = _limit(a, b, abs(i-j))[near]
                if threshold == 0 or (near and abs(a.ratio / b.ratio - 1) > .08):
                    continue
                d = _distance(a, b)
                best = min(best, (d / threshold, j))
        leader = best[1] if best[0] < 1. else i
        if leader == i:
            clusters[i] = []
            if not a.flat:
                recent.append(i)
                local[a.stream].append(i)
                for key in keys:
                    buckets[key].append(i)
        clusters[leader].append(i)
    return list(clusters.values())


def _medoid(frames, members):
    # Bounded comparisons even for one large burst.
    sample = members[::max(1, (len(members) + 19) // 20)]
    if len(members) == 1:
        return members[0], {members[0]: .5}
    loss = {i: sum(_distance(frames[i], frames[j]) for j in sample if i != j) /
            max(1, len(sample) - int(i in sample)) for i in members}
    return min(members, key=loss.get), {i: _unit(1 - v) for i, v in loss.items()}


def _novelty(frames, representatives):
    """Nearest different scene, using local neighbours and distributed visual matches."""
    history = defaultdict(lambda: deque(maxlen=8))
    recent = deque(maxlen=20)
    nearest = {}
    for i in representatives:
        a = frames[i]
        if a.flat:
            nearest[i] = 0.
            continue
        keys = [(k, (a.gradient >> (16 * k)) & 65535) for k in range(8)]
        keys.append(('rgb', tuple(a.palette[p] // 32 for p in (12, 37, 62))))
        pool = set(recent)
        for key in keys:
            pool.update(history[key])
            history[key].append(i)
        for j in pool:
            d = _distance(a, frames[j])
            nearest[i] = min(nearest.get(i, 2.), d)
            nearest[j] = min(nearest.get(j, 2.), d)
        recent.append(i)
    return {i: _unit((nearest.get(i, .54) - .14) / .8) for i in representatives}


def build(records):
    """Return per-ID signals for one shoot. Preview files must already be upright.

    Inputs are id, image (local path), taken (EXIF or ISO, optional), stream (parent
    folder, optional). Labels are not consumed. Groups nest within scenes. Missing
    times use conservative input-order proximity. Unreadable previews raise OSError.
    """
    rows = list(records)
    if not rows:
        return {}
    if len({row["id"] for row in rows}) != len(rows):
        raise ValueError("场景分析需要唯一照片编号")
    with ThreadPoolExecutor(max_workers=min(cpu_count() or 1, 6)) as pool:
        frames = list(pool.map(_frame, rows))
    order = sorted(range(len(frames)), key=lambda i: (frames[i].taken is None, frames[i].taken, i))
    scenes = _cluster(frames, order)
    centers = [_medoid(frames, members) for members in scenes]
    novelty = _novelty(frames, [pair[0] for pair in centers])
    out = {}
    group = 0
    for number, (members, (center, typical)) in enumerate(zip(scenes, centers), 1):
        for series in _cluster(frames, members, near=True):
            group += 1
            for i in series:
                image = frames[i]
                out[image.pid] = dict(scene=f"S{number:05}", group=f"G{group:05}",
                                      typical=round(typical[i], 5),
                                      visual=round(image.visual, 5),
                                      novelty=round(novelty[center], 5))
    return out
