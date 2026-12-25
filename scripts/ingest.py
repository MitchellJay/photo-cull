"""Read-only photo intake for photo-cull. Measurements are triage hints, never verdicts."""

from __future__ import annotations

import hashlib
import io
import math
import re
import stat
import warnings
from collections import defaultdict, deque
from contextlib import ExitStack, contextmanager
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageStat

RAW = set(
    ".3fr .arw .cr2 .cr3 .crw .dng .erf .fff .iiq .kdc .mef .mos .mrw .nef .nrw .orf .pef .raf .raw .rw2 .rwl .sr2 .srf .srw .x3f".split()  # noqa: SIM905
)
HEIF = {".heic", ".heif", ".hif"}
EXT = RAW | HEIF | set(".jpg .jpeg .jpe .jfif .png .webp .bmp .tif .tiff .avif .gif .psd .jxl .mpo".split())  # noqa: SIM905
LANCZOS = Image.Resampling.LANCZOS


def _natural(path):
    return [
        int(part) if pos % 2 else part
        for pos, part in enumerate(re.split(r"([0-9]+)", path.name.casefold()))
    ]


def _link(p):
    return p.is_symlink() or getattr(p, "is_junction", lambda: False)()


def _files(src):
    if _link(src):
        raise ValueError(f"不扫描链接或联接目录：{src}")
    if src.is_file():
        yield src
        return
    for path in sorted(src.iterdir(), key=lambda p: (_natural(p), p.name)):
        if _link(path):
            continue
        if path.is_dir():
            yield from _files(path)
        elif path.suffix.lower() in EXT and path.is_file() and not path.name.startswith("._"):
            yield path


def _stamp(path):
    st = path.stat(follow_symlinks=False)
    if not stat.S_ISREG(st.st_mode) or _link(path):
        raise ValueError("不是普通照片文件")
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


def _raw_preview(path):
    try:
        import rawpy
    except ImportError as exc:
        raise ValueError("未安装可选依赖 rawpy，RAW 待复核") from exc
    try:
        with rawpy.imread(str(path)) as raw:
            thumb = raw.extract_thumb()
            orientation = {3: 3, 5: 8, 6: 6}.get(raw.sizes.flip, 1)
        if thumb.format == rawpy.ThumbFormat.JPEG:
            return Image.open(io.BytesIO(thumb.data)), orientation
        if thumb.format == rawpy.ThumbFormat.BITMAP:
            return Image.fromarray(thumb.data), orientation
    except Exception as exc:
        raise ValueError(f"RAW 内嵌预览不可用，待复核（{type(exc).__name__}）") from exc
    raise ValueError("RAW 内嵌预览格式不支持")


def _rgb(img):
    if img.mode.startswith("I;16"):
        img = img.convert("I").point(lambda v: v * (255 / 65535)).convert("L")
    if getattr(img, "has_transparency_data", "A" in img.getbands() or "transparency" in img.info):
        layer = img.convert("RGBA")
        bg = Image.new("RGB", img.size, "#292929")
        bg.paste(layer, mask=layer.getchannel("A"))
        img = bg
    icc = img.info.get("icc_profile")
    if icc:
        try:
            from PIL import ImageCms
        except ImportError:
            pass
        else:
            try:
                img = ImageCms.profileToProfile(
                    img, io.BytesIO(icc), ImageCms.createProfile("sRGB"), outputMode="RGB"
                )
            except (ImageCms.PyCMSError, OSError, ValueError, TypeError):
                pass  # A damaged color profile should not hide the entire photograph.
    img = img.convert("RGB")
    img.info.clear()
    return img


@contextmanager
def _frame(path, limit=None):
    """Yield upright pixels. RAW crops are only at embedded preview resolution."""
    ext = path.suffix.lower()
    with ExitStack() as stack, warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        flip = 1
        if ext in RAW:
            im, flip = _raw_preview(path)
            kind = "RAW 内嵌预览"
        else:
            if ext in HEIF and ext not in Image.registered_extensions():
                try:
                    from pillow_heif import register_heif_opener

                    register_heif_opener()
                except ImportError as exc:
                    raise ValueError("未安装可选依赖 pillow-heif，HEIF 待复核") from exc
            im = Image.open(path)
            kind = "原图"
        stack.enter_context(im)
        if getattr(im, "n_frames", 1) > 1:
            kind += "（首帧）"
        if im.format == "TIFF":
            im.load()  # Pillow may rotate TIFFs during decoding and clear their orientation tag.
        exif = im.getexif()
        if flip != 1 and not exif.get(274):
            exif[274] = flip
        orientation = exif.get(274, 1)
        dimensions = im.size[::-1] if orientation in (5, 6, 7, 8) else im.size
        try:
            taken = str(exif.get_ifd(34665).get(36867) or exif.get(36867) or "")
        except (ValueError, KeyError, OSError, TypeError):
            taken = ""
        if not re.fullmatch(r"[0-9]{4}:[0-9]{2}:[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}", taken):
            taken = ""
        if limit:
            im.thumbnail((limit, limit), LANCZOS, reducing_gap=2.0)
        ImageOps.exif_transpose(im, in_place=True)
        yield im, dimensions, taken, kind


def _save(image, path, quality):
    # Exclusive creation avoids following or replacing an existing file, even a hard link.
    with path.open("xb") as handle:
        image.save(
            handle,
            format="JPEG",
            quality=quality,
            subsampling=0 if quality > 90 else 2,
            exif=b"",
            icc_profile=None,
        )


def crop(source_file: Path, output_jpg: Path, x: float, y: float, size: int) -> str:
    """Crop up to size × size around normalized upright coordinates, no upsampling."""
    if not (0 <= x <= 1 and 0 <= y <= 1 and isinstance(size, int) and size > 0):
        raise ValueError("中心坐标需在 0 到 1 之间，边长为正整数")
    before = _stamp(source_file)
    with _frame(source_file) as (im, _, _, kind):
        w, h = im.size
        left = max(0, min(w - size, round(x * w - size / 2)))
        top = max(0, min(h - size, round(y * h - size / 2)))
        patch = _rgb(im.crop((left, top, min(w, left + size), min(h, top + size))))
    if before != _stamp(source_file):
        raise ValueError("裁切期间源文件发生变化")
    _save(patch, output_jpg, 96)
    return kind


def _measure(preview):
    gray = preview.convert("L")
    gray.thumbnail((960, 960), LANCZOS)
    hist = gray.histogram()
    sharpness = None
    if min(gray.size) >= 3:
        lap = gray.filter(ImageFilter.Kernel((3, 3), (0, 1, 0, 1, -4, 1, 0, 1, 0), scale=4, offset=128))
        sharpness = round(
            4 * ImageStat.Stat(lap.crop((1, 1, gray.width - 1, gray.height - 1))).stddev[0], 2
        )
    return {
        "sharpness": sharpness,
        "highlights": round(100 * sum(hist[250:]) / sum(hist), 2),
        "shadows": round(100 * sum(hist[:6]) / sum(hist), 2),
    }


def _fingerprint(preview):
    gray = preview.convert("L").resize((9, 9), LANCZOS).tobytes()
    # Interleave horizontal and vertical gradients; use a small dead zone for flat skies.
    bits = 0
    for y in range(8):
        for x in range(8):
            i = 9 * y + x
            bits = (bits << 2) | ((gray[i] > gray[i + 1] + 2) << 1) | (gray[i] > gray[i + 9] + 2)
    grid = preview.resize((4, 4), LANCZOS).tobytes()
    return (
        bits,
        grid,
        preview.width / preview.height,
        ImageStat.Stat(preview.convert("L").resize((32, 32))).stddev[0],
    )


def _group(rows, fingerprints):
    """Bounded 8-band visual lookup plus exact digests. Compare only against group leaders."""
    buckets = defaultdict(lambda: deque(maxlen=64))
    recent = deque(maxlen=16)
    by_digest = {}
    leaders = []
    for index, row in enumerate(rows):
        if row.get("error"):
            continue  # Corrupt placeholders may share bytes but cannot enter a visual comparison.
        digest = row["sha256"]
        if digest and digest in by_digest:
            leader, first = by_digest[digest]
            leaders[leader].append(index)
            row["exact"] = rows[first]["id"]
            continue
        winner = None
        fp = fingerprints.get(row["id"])
        if fp:
            bits, grid, ratio, contrast = fp
            keys = [(band, (bits >> (16 * band)) & 65535) for band in range(8)]
            pool = set(recent)
            for key in keys:
                pool.update(buckets[key])
            best = (math.inf, 0)
            for k in pool:
                other, rgb, ar, std = fingerprints[rows[leaders[k][0]]["id"]]
                hamming = (bits ^ other).bit_count()
                if hamming > 14 or abs(ratio / ar - 1) > 0.035:
                    continue
                distance = math.dist(grid, rgb) / math.sqrt(len(grid))
                if distance > (3 if min(std, contrast) < 7 else 18):
                    continue
                cost = (hamming + distance / 2, k)
                if cost < best:
                    best, winner = cost, k
            if winner is None:
                for key in keys:
                    buckets[key].append(len(leaders))
                recent.append(len(leaders))
        if winner is None:
            winner = len(leaders)
            leaders.append([])
        leaders[winner].append(index)
        if digest:
            by_digest[digest] = (winner, index)
    for number, group in enumerate((g for g in leaders if len(g) > 1), 1):
        for idx in group:
            rows[idx]["group"] = f"G{number:03d}"


def sheets(rows, out, folder="sheets"):
    try:
        font = ImageFont.truetype("consola.ttf", 23)
    except OSError:
        font = ImageFont.load_default(size=21)
    ready = [row for row in rows if not row["error"]]
    for start in range(0, len(ready), 12):
        page = ready[start : start + 12]
        filename = f"{folder}/{start // 12 + 1:04d}.jpg"
        sheet = Image.new("RGB", (480 * min(4, len(page)), 380 * math.ceil(len(page) / 4)), "#141617")
        draw = ImageDraw.Draw(sheet)
        for i, row in enumerate(page):
            left, top = i % 4 * 480, i // 4 * 380
            with Image.open(out / row["thumb"]) as thumb:
                thumb.thumbnail((464, 328), LANCZOS)
                sheet.paste(thumb, (left + (480 - thumb.width) // 2, top + 8 + (328 - thumb.height) // 2))
            draw.text((left + 14, top + 342), row["id"], font=font, fill="#fcfaf7")
            draw.text((left + 375, top + 342), row.get("badge", row["group"]), font=font, fill="#ffbe73")
            row["sheet"] = filename
        _save(sheet, out / filename, 90)


def scan(source: Path, out: Path) -> list[dict]:
    """Build preview media in a separate fresh output. Caller owns project persistence."""
    if _link(source) or _link(out):
        raise ValueError("输入输出应使用实际路径")
    source = source.resolve(strict=True)
    out = out.resolve()
    if out.is_relative_to(source) or source.is_relative_to(out):
        raise ValueError("输出目录必须与原片分开")
    out.mkdir(parents=True, exist_ok=True)
    for folder in ("previews", "thumbs", "sheets"):
        (out / folder).mkdir()
    root = source if source.is_dir() else source.parent
    seen, fingerprints, rows = set(), {}, []
    for photo in _files(source):
        rel = photo.relative_to(root).as_posix()
        row = {
            "path": rel,
            "sha256": "",
            "file_bytes": 0,
            "width": 0,
            "height": 0,
            "taken": "",
            "thumb": "",
            "preview": "",
            "error": "",
            "kind": "",
            "metrics": {},
            "group": "",
            "exact": "",
            "sheet": "",
        }
        try:
            before = _stamp(photo)
            row["file_bytes"] = before[2]
            with photo.open("rb") as handle:
                row["sha256"] = hashlib.file_digest(handle, "sha256").hexdigest()
            with _frame(photo, 1920) as (im, dims, taken, kind):
                preview = _rgb(im)
            if before != _stamp(photo):
                row["sha256"] = ""
                raise ValueError("扫描期间源文件发生变化，需重新扫描")
        except Exception as exc:  # noqa: BLE001 - isolate failures from optional native decoders
            message = str(exc).replace(repr(str(photo)), repr(rel)).replace(str(photo), rel)
            row["error"] = f"{type(exc).__name__}: {message}"[:240]
        token = hashlib.sha256((row["sha256"] + "\0" + rel).encode("utf-8", "surrogatepass")).hexdigest()
        pid = token[:10]
        while pid in seen:
            if len(pid) == len(token):
                raise ValueError("照片标识冲突")
            pid = token[: len(pid) + 2]
        seen.add(pid)
        row["id"] = pid
        rows.append(row)
        if not row["error"]:
            row.update(
                width=dims[0],
                height=dims[1],
                taken=taken,
                kind=kind,
                preview=f"previews/{pid}.jpg",
                thumb=f"thumbs/{pid}.jpg",
                metrics=_measure(preview),
            )
            fingerprints[pid] = _fingerprint(preview)
            _save(preview, out / row["preview"], 91)
            preview.thumbnail((640, 640), LANCZOS)
            _save(preview, out / row["thumb"], 85)
    _group(rows, fingerprints)
    sheets(rows, out)
    return rows
