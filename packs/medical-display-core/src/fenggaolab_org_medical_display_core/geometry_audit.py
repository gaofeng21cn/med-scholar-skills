"""Zero-token deterministic SVG / R grid layout geometry auditor (`geometry_audit.v1`).

Pure Python standard library core (no Pillow/PyMuPDF/LLM required).
When optional runtime backends are available:
- `PIL.ImageFont` + `fc-match` enable real fontconfig SVG text bbox measurement
  (`bbox_source: "svg_fontconfig"`), falling back to `"svg_fallback"` otherwise.
- `fitz` (PyMuPDF) rasterizes `pdf_ref` / `--pdf` pages at 72 dpi to populate
  `confirmed_blank_pages` and detect `blank_or_monochrome_collapse`.

Reports execution diagnostics only: always sets `authority=False`,
`publication_ready=False`, and `can_create_typed_blocker=False`.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import math
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
from typing import Any, Mapping, Sequence
import xml.etree.ElementTree as ET
import zlib


SCHEMA_VERSION = "geometry_audit.v1"
DEFAULT_WIDTH_IN = 7.2
DEFAULT_HEIGHT_IN = 5.0
PT_PER_IN = 72.0
PX_PER_IN = 96.0

ALLOWED_FIX_ACTIONS = frozenset({
    "rotate_or_thin_ticks",
    "increase_font_size",
    "expand_canvas_margin",
    "relocate_legend",
    "wrap_label",
    "repel_data_labels",
    "check_render_payload",
})

_LENGTH_RE = re.compile(
    r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([A-Za-z%]*)\s*$"
)
_TRANSFORM_FN_RE = re.compile(r"([A-Za-z]+)\s*\(([^)]*)\)")
_NUM_RE = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_STYLE_PAIR_RE = re.compile(r"([A-Za-z-]+)\s*:\s*([^;]+)")
_CLIP_URL_RE = re.compile(r"url\(#([^)]+)\)")
_FORBIDDEN_XML_DECL_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)

_UNIT_TO_PT = {
    "": 72.0 / 96.0,
    "px": 72.0 / 96.0,
    "pt": 1.0,
    "pc": 12.0,
    "in": 72.0,
    "cm": 72.0 / 2.54,
    "mm": 72.0 / 25.4,
    "q": 72.0 / 101.6,
}

Affine = tuple[float, float, float, float, float, float]
IDENTITY: Affine = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


@dataclass(frozen=True)
class Box:
    element_id: str
    role: str
    x0: float
    y0: float
    x1: float
    y1: float
    bbox_source: str
    font_size_pt: float | None = None
    text: str = ""
    is_tick_or_data_label: bool = False

    @property
    def width(self) -> float:
        return max(0.0, self.x1 - self.x0)

    @property
    def height(self) -> float:
        return max(0.0, self.y1 - self.y0)

    @property
    def area(self) -> float:
        return self.width * self.height

    def as_dict(self) -> dict[str, float]:
        return {
            "x0": round(self.x0, 2),
            "y0": round(self.y0, 2),
            "x1": round(self.x1, 2),
            "y1": round(self.y1, 2),
        }


def _mul_affine(m1: Affine, m2: Affine) -> Affine:
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def _apply_affine(m: Affine, x: float, y: float) -> tuple[float, float]:
    a, b, c, d, e, f = m
    return a * x + c * y + e, b * x + d * y + f


def _affine_scale(m: Affine) -> float:
    a, b, c, d, _, _ = m
    sx = math.hypot(a, b)
    sy = math.hypot(c, d)
    return min(sx, sy)


def _parse_transform(expr: str | None) -> Affine:
    if not expr:
        return IDENTITY
    current = IDENTITY
    for match in _TRANSFORM_FN_RE.finditer(expr):
        name = match.group(1).lower()
        nums = [float(n) for n in _NUM_RE.findall(match.group(2))]
        if name == "matrix" and len(nums) == 6:
            mat: Affine = (nums[0], nums[1], nums[2], nums[3], nums[4], nums[5])
        elif name == "translate" and len(nums) >= 1:
            mat = (1.0, 0.0, 0.0, 1.0, nums[0], nums[1] if len(nums) > 1 else 0.0)
        elif name == "scale" and len(nums) >= 1:
            sx = nums[0]
            sy = nums[1] if len(nums) > 1 else sx
            mat = (sx, 0.0, 0.0, sy, 0.0, 0.0)
        elif name == "rotate" and len(nums) >= 1:
            rad = math.radians(nums[0])
            cos_a, sin_a = math.cos(rad), math.sin(rad)
            rot: Affine = (cos_a, sin_a, -sin_a, cos_a, 0.0, 0.0)
            if len(nums) >= 3:
                cx, cy = nums[1], nums[2]
                mat = _mul_affine(_mul_affine((1, 0, 0, 1, cx, cy), rot), (1, 0, 0, 1, -cx, -cy))
            else:
                mat = rot
        else:
            continue
        current = _mul_affine(current, mat)
    return current


def _local_tag(tag: str) -> str:
    if tag.startswith("{") and "}" in tag:
        return tag.split("}", 1)[1].lower()
    return tag.lower()


def _parse_style_dict(elem: ET.Element) -> dict[str, str]:
    style: dict[str, str] = {}
    raw = elem.get("style") or ""
    for k, v in _STYLE_PAIR_RE.findall(raw):
        style[k.strip().lower()] = v.strip()
    return style


def _get_attr(elem: ET.Element, name: str, inherited: Mapping[str, str]) -> str | None:
    style = _parse_style_dict(elem)
    if name in style:
        return style[name]
    val = elem.get(name)
    if val is not None:
        return val
    return inherited.get(name)


def _length_to_pt(value: str | None, *, default_unit: str = "px") -> float | None:
    if value is None:
        return None
    m = _LENGTH_RE.match(value)
    if not m:
        return None
    num = float(m.group(1))
    unit = (m.group(2) or default_unit).lower()
    if unit == "%" or unit not in _UNIT_TO_PT:
        return None
    if not math.isfinite(num):
        return None
    return num * _UNIT_TO_PT[unit]


def _has_cjk(text: str) -> bool:
    return any(
        (0x2E80 <= ord(ch) <= 0x9FFF)
        or (0xAC00 <= ord(ch) <= 0xD7AF)
        or (0xFF00 <= ord(ch) <= 0xFFEF)
        for ch in text
    )


def _estimate_text_width_user(text: str, font_size_user: float) -> float:
    total = 0.0
    for ch in text:
        code = ord(ch)
        if (0x2E80 <= code <= 0x9FFF) or (0xAC00 <= code <= 0xD7AF) or (0xFF00 <= code <= 0xFFEF):
            total += 1.0
        elif ch.isspace():
            total += 0.30
        elif ch in "ilI.,:;|!'`":
            total += 0.30
        elif ch in "mwMW@#%":
            total += 0.80
        elif ch.isupper():
            total += 0.66
        else:
            total += 0.56
    return max(font_size_user * 0.4, total * font_size_user)


_FONT_REF_PX = 64.0
_FONT_PATH_CACHE: dict[tuple[str, str, str, bool], str | None] = {}
_PIL_FONT_CACHE: dict[str, Any] = {}


def _load_optional_pil_imagefont() -> Any | None:
    try:
        from PIL import ImageFont  # type: ignore[import-not-found]
    except Exception:
        return None
    return ImageFont


def _load_optional_fitz() -> Any | None:
    try:
        import fitz  # type: ignore[import-not-found]
    except Exception:
        return None
    return fitz


def _normalize_font_family(raw_family: str | None) -> str:
    if not raw_family:
        return "sans-serif"
    for item in raw_family.split(","):
        cleaned = item.strip().strip("'\"")
        if cleaned:
            return cleaned
    return "sans-serif"


def _resolve_fontconfig_path(
    family: str,
    font_weight: str,
    font_style: str,
    *,
    cjk: bool,
) -> str | None:
    fc_match = shutil.which("fc-match")
    if not fc_match:
        return None
    key = (family.lower(), font_weight.lower(), font_style.lower(), cjk)
    if key in _FONT_PATH_CACHE:
        return _FONT_PATH_CACHE[key]
    pattern = family
    if cjk and "cjk" not in pattern.lower() and "noto" not in pattern.lower() and "han" not in pattern.lower():
        pattern = f"{pattern}:lang=zh-cn"
    if font_weight.lower() in {"bold", "700", "800", "900"}:
        pattern = f"{pattern}:weight=bold"
    if font_style.lower() in {"italic", "oblique"}:
        pattern = f"{pattern}:slant=italic"
    resolved: str | None = None
    try:
        proc = subprocess.run(
            [fc_match, "-f", "%{file}\n", pattern],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        candidate = (proc.stdout or "").strip().splitlines()
        if proc.returncode == 0 and candidate:
            path_str = candidate[0].strip()
            if path_str and Path(path_str).is_file():
                resolved = path_str
    except Exception:
        resolved = None
    _FONT_PATH_CACHE[key] = resolved
    return resolved


def _measure_text_metrics_user(
    text: str,
    fs_user: float,
    *,
    font_family: str | None,
    font_weight: str | None,
    font_style: str | None,
    pil_imagefont: Any | None,
) -> tuple[float, float, float, str]:
    """Return `(width_user, top_offset_user, bottom_offset_user, bbox_source)`.

    `top_offset_user` is relative to baseline (typically negative ascent),
    and `bottom_offset_user` is positive descent.
    """
    if pil_imagefont is not None:
        family = _normalize_font_family(font_family)
        font_path = _resolve_fontconfig_path(
            family,
            font_weight or "normal",
            font_style or "normal",
            cjk=_has_cjk(text),
        )
        if font_path:
            font = _PIL_FONT_CACHE.get(font_path)
            if font is None and font_path not in _PIL_FONT_CACHE:
                try:
                    font = pil_imagefont.truetype(font_path, size=int(_FONT_REF_PX))
                except Exception:
                    font = False
                _PIL_FONT_CACHE[font_path] = font
            if font:
                scale = fs_user / _FONT_REF_PX
                try:
                    bbox = font.getbbox(text, anchor="ls")
                    width = max(fs_user * 0.4, (float(bbox[2]) - float(bbox[0])) * scale)
                    top = float(bbox[1]) * scale
                    bottom = float(bbox[3]) * scale
                    if bottom <= top:
                        top, bottom = -0.8 * fs_user, 0.25 * fs_user
                    return width, top, bottom, "svg_fontconfig"
                except Exception:
                    try:
                        width = max(fs_user * 0.4, float(font.getlength(text)) * scale)
                        return width, -0.8 * fs_user, 0.25 * fs_user, "svg_fontconfig"
                    except Exception:
                        pass
    return _estimate_text_width_user(text, fs_user), -0.8 * fs_user, 0.25 * fs_user, "svg_fallback"


def _intersection_area(a: Box, b: Box) -> float:
    ix0 = max(a.x0, b.x0)
    iy0 = max(a.y0, b.y0)
    ix1 = min(a.x1, b.x1)
    iy1 = min(a.y1, b.y1)
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    return (ix1 - ix0) * (iy1 - iy0)


def _intersection_box(a: Box, b: Box) -> Box | None:
    ix0 = max(a.x0, b.x0)
    iy0 = max(a.y0, b.y0)
    ix1 = min(a.x1, b.x1)
    iy1 = min(a.y1, b.y1)
    if ix1 <= ix0 or iy1 <= iy0:
        return None
    return Box("intersection", "intersection", ix0, iy0, ix1, iy1, a.bbox_source)


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _decode_png_rgb_samples(png_bytes: bytes) -> tuple[int, int, list[tuple[int, int, int]]]:
    """Pure-stdlib PNG decoder for 8-bit Gray/RGB/RGBA/Palette images."""
    if len(png_bytes) < 8 or png_bytes[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Invalid PNG signature")
    pos = 8
    width = height = bit_depth = color_type = interlace = 0
    palette: list[tuple[int, int, int]] = []
    idat = bytearray()
    while pos + 8 <= len(png_bytes):
        length, ctype = struct.unpack(">I4s", png_bytes[pos : pos + 8])
        pos += 8
        chunk = png_bytes[pos : pos + length]
        pos += length + 4  # skip CRC
        if ctype == b"IHDR":
            width, height, bit_depth, color_type, comp, flt, interlace = struct.unpack(">IIBBBBB", chunk)
            if comp != 0 or flt != 0 or interlace != 0:
                raise ValueError("Unsupported interlaced/compressed PNG mode")
        elif ctype == b"PLTE":
            palette = [(chunk[i], chunk[i + 1], chunk[i + 2]) for i in range(0, len(chunk), 3)]
        elif ctype == b"IDAT":
            idat.extend(chunk)
        elif ctype == b"IEND":
            break
    if width <= 0 or height <= 0 or bit_depth != 8:
        raise ValueError(f"Unsupported PNG dimensions/depth: {width}x{height}@{bit_depth}")
    channels_map = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
    if color_type not in channels_map:
        raise ValueError(f"Unsupported PNG color type: {color_type}")
    bpp = channels_map[color_type]
    stride = width * bpp
    raw = zlib.decompress(bytes(idat))
    expected = height * (stride + 1)
    if len(raw) != expected:
        raise ValueError(f"Corrupt PNG scanline payload: got {len(raw)}, expected {expected}")

    rows: list[bytearray] = []
    offset = 0
    for _ in range(height):
        ftype = raw[offset]
        offset += 1
        row = bytearray(raw[offset : offset + stride])
        offset += stride
        prev = rows[-1] if rows else None
        if ftype == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif ftype == 2 and prev is not None:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                up = prev[i] if prev is not None else 0
                row[i] = (row[i] + ((left + up) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                up = prev[i] if prev is not None else 0
                ul = prev[i - bpp] if (prev is not None and i >= bpp) else 0
                row[i] = (row[i] + _paeth(left, up, ul)) & 0xFF
        rows.append(row)

    step_y = max(1, height // 128)
    step_x = max(1, width // 128)
    samples: list[tuple[int, int, int]] = []
    for y in range(0, height, step_y):
        r = rows[y]
        for x in range(0, width, step_x):
            base = x * bpp
            if color_type == 0:
                v = r[base]
                samples.append((v, v, v))
            elif color_type == 2:
                samples.append((r[base], r[base + 1], r[base + 2]))
            elif color_type == 3:
                idx = r[base]
                samples.append(palette[idx] if idx < len(palette) else (255, 255, 255))
            elif color_type == 4:
                v, a = r[base], r[base + 1]
                blended = int((v * a + 255 * (255 - a)) / 255)
                samples.append((blended, blended, blended))
            else:
                cr, cg, cb, ca = r[base], r[base + 1], r[base + 2], r[base + 3]
                samples.append((
                    int((cr * ca + 255 * (255 - ca)) / 255),
                    int((cg * ca + 255 * (255 - ca)) / 255),
                    int((cb * ca + 255 * (255 - ca)) / 255),
                ))
    return width, height, samples


def _analyze_rgb_samples(
    width: int,
    height: int,
    samples: list[tuple[int, int, int]],
) -> dict[str, Any]:
    if not samples:
        return {
            "width_px": width,
            "height_px": height,
            "unique_colors": 0,
            "non_bg_ratio": 0.0,
            "luminance_std": 0.0,
            "uniform_channels": True,
        }
    counts: dict[tuple[int, int, int], int] = {}
    r_min = g_min = b_min = 255
    r_max = g_max = b_max = 0
    for px in samples:
        counts[px] = counts.get(px, 0) + 1
        r, g, b = px
        if r < r_min:
            r_min = r
        if r > r_max:
            r_max = r
        if g < g_min:
            g_min = g
        if g > g_max:
            g_max = g
        if b < b_min:
            b_min = b
        if b > b_max:
            b_max = b
    bg = max(counts, key=counts.get)  # type: ignore[arg-type]
    non_bg = sum(
        1
        for (r, g, b) in samples
        if max(abs(r - bg[0]), abs(g - bg[1]), abs(b - bg[2])) > 3
    )
    lums = [0.2126 * r + 0.7152 * g + 0.0722 * b for r, g, b in samples]
    mean_lum = sum(lums) / len(lums)
    var_lum = sum((lv - mean_lum) ** 2 for lv in lums) / len(lums)
    return {
        "width_px": width,
        "height_px": height,
        "unique_colors": len(counts),
        "non_bg_ratio": round(non_bg / len(samples), 6),
        "luminance_std": round(math.sqrt(var_lum), 4),
        "uniform_channels": (r_min == r_max and g_min == g_max and b_min == b_max),
    }


def _analyze_png(png_path: Path) -> dict[str, Any]:
    width, height, samples = _decode_png_rgb_samples(png_path.read_bytes())
    return _analyze_rgb_samples(width, height, samples)


def _analyze_pdf_pages_pymupdf(pdf_path: Path, fitz_module: Any) -> dict[str, Any]:
    """Rasterize every PDF page at 72 dpi via PyMuPDF and scan for blank/monochrome pages."""
    doc = fitz_module.open(str(pdf_path))
    try:
        if getattr(doc, "needs_pass", False):
            raise ValueError("PDF requires a password before visual inspection")
        page_count = int(doc.page_count)
        if page_count < 1:
            raise ValueError("PDF contains no pages")
        page_stats: list[dict[str, Any]] = []
        confirmed_blank_pages: list[int] = []
        for page_index in range(page_count):
            page = doc.load_page(page_index)
            pixmap = page.get_pixmap(
                matrix=fitz_module.Matrix(1.0, 1.0),
                colorspace=fitz_module.csRGB,
                alpha=False,
            )
            width = int(pixmap.width)
            height = int(pixmap.height)
            n_chan = int(pixmap.n)
            raw = memoryview(pixmap.samples)
            if not raw or width <= 0 or height <= 0 or n_chan < 3:
                raise ValueError(f"PDF page {page_index + 1} rendered no RGB pixels")
            step_y = max(1, height // 128)
            step_x = max(1, width // 128)
            row_stride = int(getattr(pixmap, "stride", width * n_chan))
            samples: list[tuple[int, int, int]] = []
            for y in range(0, height, step_y):
                row_off = y * row_stride
                for x in range(0, width, step_x):
                    base = row_off + x * n_chan
                    samples.append((int(raw[base]), int(raw[base + 1]), int(raw[base + 2])))
            stats = _analyze_rgb_samples(width, height, samples)
            stats["page_number"] = page_index + 1
            stats["width_pt"] = round(float(page.rect.width), 2)
            stats["height_pt"] = round(float(page.rect.height), 2)
            is_blank = (
                bool(stats["uniform_channels"])
                or int(stats["unique_colors"]) <= 1
                or float(stats["non_bg_ratio"]) < 0.002
                or float(stats["luminance_std"]) < 1.0
            )
            stats["is_blank"] = is_blank
            if is_blank:
                confirmed_blank_pages.append(page_index + 1)
            page_stats.append(stats)
        return {
            "page_count": page_count,
            "confirmed_blank_pages": confirmed_blank_pages,
            "pages": page_stats,
            "pdf_raster_backend": "pymupdf_72dpi",
        }
    finally:
        doc.close()


def _resolve_pdf_path(
    pdf_path: Path | None,
    pdf_ref: str | None,
    sibling_paths: Sequence[Path | None],
) -> Path | None:
    if pdf_path is not None and pdf_path.is_file():
        return pdf_path
    if not pdf_ref:
        return None
    ref_candidate = Path(pdf_ref)
    if ref_candidate.is_file():
        return ref_candidate
    if not ref_candidate.is_absolute():
        for sib in sibling_paths:
            if sib is not None:
                cand = sib.parent / ref_candidate
                if cand.is_file():
                    return cand
    return None


def _parse_svg_document(svg_text: str) -> tuple[float, float, str, list[Box], list[Box], int]:
    """Parse SVG XML safely (no DOCTYPE/ENTITY) and extract text boxes & clip info."""
    if _FORBIDDEN_XML_DECL_RE.search(svg_text):
        raise ValueError("Forbidden XML DOCTYPE/ENTITY declaration in SVG")
    pil_imagefont = _load_optional_pil_imagefont()
    root = ET.fromstring(svg_text)

    viewbox_raw = (root.get("viewBox") or "").strip()
    vb_nums = [float(n) for n in _NUM_RE.findall(viewbox_raw)] if viewbox_raw else []
    vb_x, vb_y, vb_w, vb_h = (vb_nums[0], vb_nums[1], vb_nums[2], vb_nums[3]) if len(vb_nums) == 4 else (0.0, 0.0, 0.0, 0.0)

    w_attr_pt = _length_to_pt(root.get("width"))
    h_attr_pt = _length_to_pt(root.get("height"))

    if w_attr_pt and h_attr_pt and w_attr_pt > 0 and h_attr_pt > 0:
        width_pt, height_pt, size_source = w_attr_pt, h_attr_pt, "svg_dimensions"
    elif vb_w > 0 and vb_h > 0:
        width_pt = vb_w * (72.0 / 96.0)
        height_pt = vb_h * (72.0 / 96.0)
        size_source = "svg_viewbox"
    else:
        width_pt = DEFAULT_WIDTH_IN * PT_PER_IN
        height_pt = DEFAULT_HEIGHT_IN * PT_PER_IN
        size_source = "default_7.2x5.0in"

    if vb_w > 0 and vb_h > 0:
        scale_x = width_pt / vb_w
        scale_y = height_pt / vb_h
        root_affine: Affine = (scale_x, 0.0, 0.0, scale_y, -vb_x * scale_x, -vb_y * scale_y)
    else:
        px_to_pt = 72.0 / 96.0
        root_affine = (px_to_pt, 0.0, 0.0, px_to_pt, 0.0, 0.0)

    # Collect rectangular clipPaths.
    clip_rects: dict[str, tuple[float, float, float, float]] = {}
    for elem in root.iter():
        if _local_tag(elem.tag) == "clippath" and elem.get("id"):
            for child in elem:
                if _local_tag(child.tag) == "rect":
                    rx = _length_to_pt(child.get("x") or "0", default_unit="px")
                    ry = _length_to_pt(child.get("y") or "0", default_unit="px")
                    rw = _length_to_pt(child.get("width") or "0", default_unit="px")
                    rh = _length_to_pt(child.get("height") or "0", default_unit="px")
                    if None not in (rx, ry, rw, rh) and rw > 0 and rh > 0:
                        # Store raw user-space rect coordinates.
                        clip_rects[elem.get("id", "")] = (
                            float(child.get("x") or 0.0),
                            float(child.get("y") or 0.0),
                            float(child.get("x") or 0.0) + float(child.get("width") or 0.0),
                            float(child.get("y") or 0.0) + float(child.get("height") or 0.0),
                        )
                        break

    text_boxes: list[Box] = []
    clipped_boxes: list[tuple[Box, Box]] = []
    renderable_count = 0
    seq = 0

    def walk(elem: ET.Element, ctm: Affine, inherited: dict[str, str], active_clip: Box | None) -> None:
        nonlocal renderable_count, seq
        tag = _local_tag(elem.tag)
        if tag in {"defs", "clippath", "metadata", "title", "desc", "style"}:
            return
        style = _parse_style_dict(elem)
        if style.get("display", elem.get("display", "")).lower() == "none":
            return
        if style.get("visibility", elem.get("visibility", "")).lower() == "hidden":
            return

        next_ctm = _mul_affine(ctm, _parse_transform(elem.get("transform")))
        next_inherited = dict(inherited)
        for key in ("font-size", "font-family", "font-weight", "font-style", "text-anchor", "data-role", "class"):
            val = style.get(key) if key in style else elem.get(key)
            if val is not None:
                next_inherited[key] = val

        clip_here = active_clip
        clip_attr = style.get("clip-path") or elem.get("clip-path")
        if clip_attr:
            m = _CLIP_URL_RE.search(clip_attr)
            if m and m.group(1) in clip_rects:
                cx0, cy0, cx1, cy1 = clip_rects[m.group(1)]
                pts = [
                    _apply_affine(next_ctm, cx0, cy0),
                    _apply_affine(next_ctm, cx1, cy0),
                    _apply_affine(next_ctm, cx0, cy1),
                    _apply_affine(next_ctm, cx1, cy1),
                ]
                clip_here = Box(
                    element_id=f"clip_{m.group(1)}",
                    role="clip_rect",
                    x0=min(p[0] for p in pts),
                    y0=min(p[1] for p in pts),
                    x1=max(p[0] for p in pts),
                    y1=max(p[1] for p in pts),
                    bbox_source="svg_fallback",
                )

        if tag in {"path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "image"}:
            renderable_count += 1
        elif tag == "text":
            content = "".join(elem.itertext()).strip()
            if content:
                renderable_count += 1
                seq += 1
                elem_id = elem.get("id") or f"svg_text_{seq:03d}"
                raw_fs = next_inherited.get("font-size") or "10"
                m_fs = _LENGTH_RE.match(raw_fs)
                if m_fs:
                    fs_val = float(m_fs.group(1))
                    fs_unit = (m_fs.group(2) or "").lower()
                    if fs_unit == "pt":
                        fs_pt = fs_val * _affine_scale(_parse_transform(elem.get("transform")))
                        # Convert pt back to user space using current viewBox ratio when no explicit scale.
                        fs_user = fs_val / max(1e-6, _affine_scale(root_affine))
                        scale_eff = _affine_scale(next_ctm)
                        # Approximate physical pt cleanly:
                        fs_pt_eff = fs_val * (_affine_scale(next_ctm) / max(1e-6, _affine_scale(root_affine)))
                        _ = fs_pt
                    else:
                        fs_user = fs_val
                        fs_pt_eff = fs_user * _affine_scale(next_ctm)
                else:
                    fs_user = 10.0
                    fs_pt_eff = fs_user * _affine_scale(next_ctm)

                x_nums = _NUM_RE.findall(elem.get("x") or "0")
                y_nums = _NUM_RE.findall(elem.get("y") or "0")
                tx = float(x_nums[0]) if x_nums else 0.0
                ty = float(y_nums[0]) if y_nums else 0.0
                tw, top_off, bot_off, box_source = _measure_text_metrics_user(
                    content,
                    fs_user,
                    font_family=next_inherited.get("font-family"),
                    font_weight=next_inherited.get("font-weight"),
                    font_style=next_inherited.get("font-style"),
                    pil_imagefont=pil_imagefont,
                )
                anchor = (next_inherited.get("text-anchor") or "start").lower()
                if anchor == "middle":
                    ux0, ux1 = tx - tw / 2.0, tx + tw / 2.0
                elif anchor == "end":
                    ux0, ux1 = tx - tw, tx
                else:
                    ux0, ux1 = tx, tx + tw
                uy0, uy1 = ty + top_off, ty + bot_off

                corners = [
                    _apply_affine(next_ctm, ux0, uy0),
                    _apply_affine(next_ctm, ux1, uy0),
                    _apply_affine(next_ctm, ux0, uy1),
                    _apply_affine(next_ctm, ux1, uy1),
                ]
                role_hint = (elem.get("data-role") or next_inherited.get("class") or "text").lower()
                is_tick_or_lbl = any(k in role_hint or k in elem_id.lower() for k in ("tick", "label", "at_risk"))
                box = Box(
                    element_id=elem_id,
                    role=role_hint,
                    x0=min(p[0] for p in corners),
                    y0=min(p[1] for p in corners),
                    x1=max(p[0] for p in corners),
                    y1=max(p[1] for p in corners),
                    bbox_source=box_source,
                    font_size_pt=round(fs_pt_eff, 3),
                    text=content,
                    is_tick_or_data_label=is_tick_or_lbl,
                )
                text_boxes.append(box)
                if clip_here is not None:
                    clipped_boxes.append((box, clip_here))
            return

        for child in elem:
            walk(child, next_ctm, next_inherited, clip_here)

    walk(root, root_affine, {}, None)
    # Pair clipped_boxes neatly inside text_boxes return (encode clip checks below via second list).
    clip_pairs = [b for b in clipped_boxes]
    return width_pt, height_pt, size_source, text_boxes, clip_pairs, renderable_count  # type: ignore[return-value]


def _make_finding(
    idx: int,
    rule_id: str,
    severity: str,
    element_ids: list[str],
    bbox_source: str,
    bbox_pt: dict[str, float] | None,
    measured: dict[str, Any],
    threshold: dict[str, Any],
    action: str,
    target: str,
    params: dict[str, Any],
    rationale: str,
) -> dict[str, Any]:
    assert action in ALLOWED_FIX_ACTIONS
    return {
        "finding_id": f"ga_{idx:04d}",
        "rule_id": rule_id,
        "severity": severity,
        "element_ids": element_ids,
        "bbox_source": bbox_source,
        "bbox_pt": bbox_pt,
        "measured": measured,
        "threshold": threshold,
        "suggested_fix": {
            "action": action,
            "target": target,
            "params": params,
            "rationale": rationale,
        },
    }


def _audit_layout_sidecar(
    sidecar: Mapping[str, Any],
    fallback_w_pt: float,
    fallback_h_pt: float,
) -> tuple[float, float, str | None, list[Box], list[Box], list[Box], list[Box], list[dict[str, Any]]]:
    """Validate layout_sidecar.json geometry and project boxes into pt coordinates."""
    raw_issues: list[dict[str, Any]] = []
    dev_phys = sidecar.get("device_physical")
    width_pt, height_pt, src = fallback_w_pt, fallback_h_pt, None
    if isinstance(dev_phys, dict):
        w_in = dev_phys.get("width_in")
        h_in = dev_phys.get("height_in")
        if (
            isinstance(w_in, (int, float))
            and not isinstance(w_in, bool)
            and isinstance(h_in, (int, float))
            and not isinstance(h_in, bool)
            and math.isfinite(float(w_in))
            and math.isfinite(float(h_in))
            and float(w_in) > 0
            and float(h_in) > 0
        ):
            width_pt = float(w_in) * PT_PER_IN
            height_pt = float(h_in) * PT_PER_IN
            src = "layout_sidecar.device_physical"

    def check_box(family: str, idx: int, obj: Any, *, must_have_area: bool, source: str) -> Box | None:
        if not isinstance(obj, dict):
            raw_issues.append(("invalid_geometry", "fail", [f"{family}[{idx}]"], source, None, {"error": "not_object"}, {"valid_box": True}, "check_render_payload", family, {}, f"{family}[{idx}] is not a JSON object."))  # type: ignore[arg-type]
            return None
        coords: dict[str, float] = {}
        for k in ("x0", "y0", "x1", "y1"):
            val = obj.get(k)
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)):
                raw_issues.append(("invalid_geometry", "fail", [str(obj.get("box_id") or f"{family}[{idx}]")], source, None, {"invalid_coord": k, "value": val}, {"finite": True}, "check_render_payload", family, {}, f"Non-finite or missing coordinate {k} in {family}[{idx}]."))  # type: ignore[arg-type]
                return None
            coords[k] = float(val)
        bw = coords["x1"] - coords["x0"]
        bh = coords["y1"] - coords["y0"]
        bid = str(obj.get("box_id") or obj.get("element_id") or f"{family}_{idx}")
        if bw < 0 or bh < 0:
            raw_issues.append(("invalid_geometry", "fail", [bid], source, None, {"width": bw, "height": bh}, {"non_negative": True}, "check_render_payload", bid, {}, f"Inverted geometry in {bid}."))  # type: ignore[arg-type]
            return None
        if must_have_area and (bw == 0 or bh == 0):
            raw_issues.append(("invalid_geometry", "fail", [bid], source, None, {"width": bw, "height": bh}, {"positive_area": True}, "check_render_payload", bid, {}, f"Zero-area box in {bid}."))  # type: ignore[arg-type]
            return None
        if not must_have_area and bw == 0 and bh == 0:
            raw_issues.append(("invalid_geometry", "fail", [bid], source, None, {"width": 0.0, "height": 0.0}, {"nonzero_span": True}, "check_render_payload", bid, {}, f"Degenerate point box in {bid}."))  # type: ignore[arg-type]
            return None
        is_norm = coords["x1"] <= 1.5 and coords["y1"] <= 1.5 and coords["x0"] >= -0.5 and coords["y0"] >= -0.5 and family != "text_boxes_pt"
        sx = width_pt if is_norm else 1.0
        sy = height_pt if is_norm else 1.0
        fs = obj.get("font_size_pt")
        fs_pt = float(fs) if isinstance(fs, (int, float)) and not isinstance(fs, bool) and math.isfinite(float(fs)) else None
        role = str(obj.get("box_type") or obj.get("role") or family)
        return Box(
            element_id=bid,
            role=role,
            x0=coords["x0"] * sx,
            y0=coords["y0"] * sy,
            x1=coords["x1"] * sx,
            y1=coords["y1"] * sy,
            bbox_source=source,
            font_size_pt=fs_pt,
            text=str(obj.get("text") or ""),
            is_tick_or_data_label=any(tok in role.lower() or tok in bid.lower() for tok in ("tick", "label", "at_risk")),
        )

    dev = sidecar.get("device")
    if isinstance(dev, dict):
        check_box("device", 0, dev, must_have_area=True, source="layout_sidecar")
    else:
        raw_issues.append(("invalid_geometry", "fail", ["device"], "layout_sidecar", None, {"error": "missing_device"}, {"valid_box": True}, "check_render_payload", "device", {}, "layout_sidecar.device is missing or invalid."))  # type: ignore[arg-type]

    layout_boxes: list[Box] = []
    panel_boxes: list[Box] = []
    guide_boxes: list[Box] = []
    text_boxes: list[Box] = []

    for fam, target, must_area in (
        ("layout_boxes", layout_boxes, False),
        ("panel_boxes", panel_boxes, True),
        ("guide_boxes", guide_boxes, False),
    ):
        rows = sidecar.get(fam, [])
        if not isinstance(rows, list):
            raw_issues.append(("invalid_geometry", "fail", [fam], "layout_sidecar", None, {"error": "not_array"}, {"is_array": True}, "check_render_payload", fam, {}, f"layout_sidecar.{fam} must be an array."))  # type: ignore[arg-type]
            continue
        for i, row in enumerate(rows):
            b = check_box(fam, i, row, must_have_area=must_area, source="layout_sidecar")
            if b is not None:
                target.append(b)

    if not (layout_boxes or panel_boxes or guide_boxes):
        raw_issues.append(("invalid_geometry", "fail", ["layout_sidecar"], "layout_sidecar", None, {"total_boxes": 0}, {"min_boxes": 1}, "check_render_payload", "layout_sidecar", {}, "layout_sidecar contains no layout, panel, or guide boxes."))  # type: ignore[arg-type]

    raw_text_boxes = sidecar.get("text_boxes", [])
    if isinstance(raw_text_boxes, list):
        for i, row in enumerate(raw_text_boxes):
            b = check_box("text_boxes_pt" if (isinstance(row, dict) and row.get("units") == "pt") else "text_boxes", i, row, must_have_area=False, source="grid_sidecar")
            if b is not None:
                text_boxes.append(b)

    return width_pt, height_pt, src, layout_boxes, panel_boxes, guide_boxes, text_boxes, raw_issues


def audit_geometry(
    *,
    svg_path: Path | None = None,
    sidecar_path: Path | None = None,
    png_path: Path | None = None,
    pdf_path: Path | None = None,
    pdf_ref: str | None = None,
    max_auto_repair_rounds: int = 2,
    round_index: int = 0,
) -> dict[str, Any]:
    """Run deterministic 0-token geometry audit across SVG, layout sidecar, PNG, and/or PDF."""
    width_pt = DEFAULT_WIDTH_IN * PT_PER_IN
    height_pt = DEFAULT_HEIGHT_IN * PT_PER_IN
    size_source = "default_7.2x5.0in"
    svg_text_boxes: list[Box] = []
    clip_pairs: list[tuple[Box, Box]] = []
    renderable_count = 0
    svg_parse_ok = False

    pending: list[tuple[Any, ...]] = []
    layout_boxes: list[Box] = []
    panel_boxes: list[Box] = []
    guide_boxes: list[Box] = []
    sidecar_text_boxes: list[Box] = []

    if svg_path is not None and svg_path.is_file():
        svg_text = svg_path.read_text(encoding="utf-8")
        width_pt, height_pt, size_source, svg_text_boxes, clip_pairs, renderable_count = _parse_svg_document(svg_text)  # type: ignore[assignment]
        svg_parse_ok = True

    if sidecar_path is not None and sidecar_path.is_file():
        sidecar_doc = json.loads(sidecar_path.read_text(encoding="utf-8"))
        if not isinstance(sidecar_doc, dict):
            pending.append(("invalid_geometry", "fail", ["layout_sidecar"], "layout_sidecar", None, {"error": "not_object"}, {"valid_object": True}, "check_render_payload", "layout_sidecar", {}, "layout_sidecar must be a JSON object."))
        else:
            sw, sh, ssrc, layout_boxes, panel_boxes, guide_boxes, sidecar_text_boxes, s_issues = _audit_layout_sidecar(sidecar_doc, width_pt, height_pt)
            width_pt, height_pt = sw, sh
            if ssrc:
                size_source = ssrc
            pending.extend(s_issues)

    # Prefer R grid measured text_boxes when present; otherwise use SVG-derived text boxes.
    text_boxes = sidecar_text_boxes if sidecar_text_boxes else svg_text_boxes

    # 1. Text bbox overlap check.
    overlap_pair_count = 0
    max_overlap_ratio = 0.0
    max_overlap_area = 0.0
    for i in range(len(text_boxes)):
        a = text_boxes[i]
        if a.area <= 0:
            continue
        for j in range(i + 1, len(text_boxes)):
            b = text_boxes[j]
            if b.area <= 0:
                continue
            inter = _intersection_box(a, b)
            if inter is None:
                continue
            a_int = inter.area
            min_area = min(a.area, b.area)
            ratio = a_int / min_area if min_area > 0 else 0.0
            # Ignore exact identical double-drawn halo strokes/text.
            if a.text and a.text == b.text and ratio > 0.98:
                continue
            max_overlap_ratio = max(max_overlap_ratio, ratio)
            max_overlap_area = max(max_overlap_area, a_int)
            fail_ratio = 0.10 if (a.is_tick_or_data_label or b.is_tick_or_data_label) else 0.15
            if ratio >= fail_ratio or a_int >= 6.0:
                severity = "fail"
            elif ratio >= 0.05 or a_int >= 2.0:
                severity = "warn"
            else:
                continue
            overlap_pair_count += 1
            action = "rotate_or_thin_ticks" if (a.is_tick_or_data_label or b.is_tick_or_data_label) else "repel_data_labels"
            target = "axis_x_ticks" if action == "rotate_or_thin_ticks" else "text_labels"
            pending.append((
                "text_bbox_overlap",
                severity,
                sorted([a.element_id, b.element_id]),
                a.bbox_source,
                inter.as_dict(),
                {"overlap_ratio": round(ratio, 4), "overlap_area_pt2": round(a_int, 2)},
                {"warn_ratio": 0.05, "fail_ratio": fail_ratio, "fail_area_pt2": 6.0},
                action,
                target,
                {"angle_deg": 30, "min_tick_spacing_pt": 18.0} if action == "rotate_or_thin_ticks" else {"padding_pt": 4.0},
                f"Text boxes overlap by {ratio * 100:.1f}% ({a_int:.2f} pt2).",
            ))

    # Title vs panel/guide overlap (layout_boxes vs panel_boxes / guide_boxes).
    for lbox in layout_boxes:
        if "title" not in lbox.role.lower():
            continue
        for other in [*panel_boxes, *guide_boxes]:
            inter = _intersection_box(lbox, other)
            if inter is None:
                continue
            min_area = min(lbox.area, other.area)
            ratio = inter.area / min_area if min_area > 0 else 0.0
            if ratio >= 0.05:
                overlap_pair_count += 1
                max_overlap_ratio = max(max_overlap_ratio, ratio)
                max_overlap_area = max(max_overlap_area, inter.area)
                pending.append((
                    "text_bbox_overlap",
                    "fail",
                    sorted([lbox.element_id, other.element_id]),
                    "layout_sidecar",
                    inter.as_dict(),
                    {"overlap_ratio": round(ratio, 4), "overlap_area_pt2": round(inter.area, 2)},
                    {"fail_ratio": 0.05},
                    "relocate_legend" if other in guide_boxes else "expand_canvas_margin",
                    other.element_id,
                    {"expand_top_margin_pt": 12.0},
                    f"Title box '{lbox.element_id}' overlaps '{other.element_id}' by {ratio * 100:.1f}%.",
                ))

    # 2. Canvas and clipPath clipping check.
    clip_count = 0
    for box in [*text_boxes, *layout_boxes, *panel_boxes, *guide_boxes]:
        depth = max(
            -box.x0,
            -box.y0,
            box.x1 - width_pt,
            box.y1 - height_pt,
            0.0,
        )
        if depth <= 0.5:
            continue
        clip_count += 1
        is_text = box in text_boxes
        severity = "fail" if (depth > 1.0 and is_text) or depth > 2.0 else "warn"
        margin = "left" if -box.x0 >= depth - 0.01 else "right" if box.x1 - width_pt >= depth - 0.01 else "top" if -box.y0 >= depth - 0.01 else "bottom"
        pending.append((
            "canvas_clip",
            severity,
            [box.element_id],
            box.bbox_source,
            box.as_dict(),
            {"clip_depth_pt": round(depth, 2), "edge": margin},
            {"warn_pt": 0.5, "fail_pt": 1.0 if is_text else 2.0},
            "expand_canvas_margin",
            f"margin_{margin}",
            {f"expand_{margin}_margin_pt": round(max(8.0, depth + 4.0), 1)},
            f"Element '{box.element_id}' clips {depth:.2f} pt beyond the {margin} canvas boundary.",
        ))

    for box, clip_rect in clip_pairs:
        inter_area = _intersection_area(box, clip_rect)
        if box.area > 0:
            visible_ratio = inter_area / box.area
            if visible_ratio < 0.95:
                clip_count += 1
                pending.append((
                    "canvas_clip",
                    "fail",
                    [box.element_id, clip_rect.element_id],
                    box.bbox_source,
                    box.as_dict(),
                    {"visible_ratio": round(visible_ratio, 4)},
                    {"min_visible_ratio": 0.95},
                    "wrap_label",
                    box.element_id,
                    {"expand_clip_margin_pt": 6.0},
                    f"Text '{box.element_id}' is clipped to {visible_ratio * 100:.1f}% visibility by '{clip_rect.element_id}'.",
                ))

    # 3. Minimum physical font size check (>= 6.0 pt redline; < 7.0 pt warning).
    min_font_pt: float | None = None
    for box in text_boxes:
        if box.font_size_pt is None:
            continue
        min_font_pt = box.font_size_pt if min_font_pt is None else min(min_font_pt, box.font_size_pt)
        if box.font_size_pt < 6.0:
            severity = "fail"
        elif box.font_size_pt < 7.0:
            severity = "warn"
        else:
            continue
        pending.append((
            "min_font_size_violation",
            severity,
            [box.element_id],
            box.bbox_source,
            box.as_dict(),
            {"font_size_pt": round(box.font_size_pt, 2)},
            {"warn_pt": 7.0, "fail_pt": 6.0},
            "increase_font_size",
            box.element_id,
            {"min_font_size_pt": 6.5, "expand_bottom_margin_pt": 8.0},
            f"Effective rendered font size {box.font_size_pt:.2f} pt is below the 6.0 pt floor.",
        ))

    # 4. Blank / monochrome collapse detection (PNG and/or 72 dpi PyMuPDF PDF scan).
    non_bg_ratio: float | None = None
    lum_std: float | None = None
    unique_colors: int | None = None
    confirmed_blank_pages: list[int] = []
    pdf_page_count: int | None = None
    pdf_raster_backend: str | None = None

    resolved_pdf = _resolve_pdf_path(pdf_path, pdf_ref, (svg_path, png_path, sidecar_path))
    fitz_module = _load_optional_fitz() if resolved_pdf is not None else None
    pdf_scan: dict[str, Any] | None = None
    if resolved_pdf is not None and fitz_module is not None:
        pdf_scan = _analyze_pdf_pages_pymupdf(resolved_pdf, fitz_module)
        pdf_page_count = int(pdf_scan["page_count"])
        pdf_raster_backend = str(pdf_scan["pdf_raster_backend"])
        confirmed_blank_pages = list(pdf_scan["confirmed_blank_pages"])
        if confirmed_blank_pages:
            for pstat in pdf_scan["pages"]:
                if not pstat["is_blank"]:
                    continue
                pno = int(pstat["page_number"])
                pending.append((
                    "blank_or_monochrome_collapse",
                    "fail",
                    [f"pdf_page_{pno}"],
                    "pdf_pymupdf_72dpi",
                    {"x0": 0.0, "y0": 0.0, "x1": pstat["width_pt"], "y1": pstat["height_pt"]},
                    {
                        "page_number": pno,
                        "unique_colors": pstat["unique_colors"],
                        "non_bg_ratio": pstat["non_bg_ratio"],
                        "luminance_std": pstat["luminance_std"],
                    },
                    {"min_unique_colors": 2, "min_non_bg_ratio": 0.002, "min_luminance_std": 1.0},
                    "check_render_payload",
                    f"pdf_page_{pno}",
                    {"verify_device_close": True, "verify_data_range": True},
                    f"PDF page {pno} rendered at 72 dpi appears blank or collapsed to a uniform color.",
                ))

    if png_path is not None and png_path.is_file():
        png_stats = _analyze_png(png_path)
        non_bg_ratio = png_stats["non_bg_ratio"]
        lum_std = png_stats["luminance_std"]
        unique_colors = png_stats["unique_colors"]
        if unique_colors <= 1 or non_bg_ratio < 0.002 or lum_std < 1.0:
            pending.append((
                "blank_or_monochrome_collapse",
                "fail",
                ["raster_canvas"],
                "raster_png",
                {"x0": 0.0, "y0": 0.0, "x1": round(width_pt, 2), "y1": round(height_pt, 2)},
                {"unique_colors": unique_colors, "non_bg_ratio": non_bg_ratio, "luminance_std": lum_std},
                {"min_unique_colors": 2, "min_non_bg_ratio": 0.002, "min_luminance_std": 1.0},
                "check_render_payload",
                "render_device",
                {"verify_device_close": True, "verify_data_range": True},
                "Rendered PNG appears blank or collapsed to a single uniform color.",
            ))
        elif non_bg_ratio < 0.01:
            pending.append((
                "blank_or_monochrome_collapse",
                "warn",
                ["raster_canvas"],
                "raster_png",
                {"x0": 0.0, "y0": 0.0, "x1": round(width_pt, 2), "y1": round(height_pt, 2)},
                {"non_bg_ratio": non_bg_ratio, "luminance_std": lum_std},
                {"warn_non_bg_ratio": 0.01},
                "check_render_payload",
                "render_device",
                {"verify_data_range": True},
                "Rendered PNG has very low non-background pixel density (< 1%).",
            ))
    elif pdf_scan is not None and pdf_scan["pages"]:
        worst_page = min(pdf_scan["pages"], key=lambda p: (float(p["non_bg_ratio"]), float(p["luminance_std"])))
        non_bg_ratio = worst_page["non_bg_ratio"]
        lum_std = worst_page["luminance_std"]
        unique_colors = worst_page["unique_colors"]
        if not confirmed_blank_pages and float(non_bg_ratio) < 0.01:
            pending.append((
                "blank_or_monochrome_collapse",
                "warn",
                [f"pdf_page_{worst_page['page_number']}"],
                "pdf_pymupdf_72dpi",
                {"x0": 0.0, "y0": 0.0, "x1": worst_page["width_pt"], "y1": worst_page["height_pt"]},
                {"page_number": worst_page["page_number"], "non_bg_ratio": non_bg_ratio, "luminance_std": lum_std},
                {"warn_non_bg_ratio": 0.01},
                "check_render_payload",
                "render_device",
                {"verify_data_range": True},
                "Rendered PDF page has very low non-background pixel density (< 1%).",
            ))
    elif svg_parse_ok and renderable_count == 0:
        pending.append((
            "blank_or_monochrome_collapse",
            "fail",
            ["svg_canvas"],
            "svg_fallback",
            {"x0": 0.0, "y0": 0.0, "x1": round(width_pt, 2), "y1": round(height_pt, 2)},
            {"renderable_element_count": 0},
            {"min_renderable_elements": 1},
            "check_render_payload",
            "svg_canvas",
            {"verify_data_range": True},
            "SVG contains zero visible renderable elements.",
        ))

    # Summarize primary bbox measurement source across active text boxes.
    bbox_source_counts: dict[str, int] = {}
    for box in text_boxes:
        bbox_source_counts[box.bbox_source] = bbox_source_counts.get(box.bbox_source, 0) + 1
    if sidecar_text_boxes:
        primary_bbox_source = "grid_sidecar"
    elif bbox_source_counts.get("svg_fontconfig", 0) > 0:
        primary_bbox_source = "svg_fontconfig"
    else:
        primary_bbox_source = "svg_fallback"

    # Deterministic ordering: fail before warn, rule_id asc, element_ids asc.
    pending.sort(key=lambda row: (0 if row[1] == "fail" else 1, row[0], tuple(row[2])))
    findings = [_make_finding(i + 1, *row) for i, row in enumerate(pending)]
    fail_count = sum(1 for f in findings if f["severity"] == "fail")
    warn_count = sum(1 for f in findings if f["severity"] == "warn")
    status = "fail" if fail_count > 0 else "warn" if warn_count > 0 else "pass"

    return {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "bbox_source": primary_bbox_source,
        "authority": False,
        "publication_ready": False,
        "can_create_typed_blocker": False,
        "target_refs": {
            "svg_ref": svg_path.name if svg_path else None,
            "pdf_ref": pdf_ref if pdf_ref is not None else (pdf_path.name if pdf_path else None),
            "png_ref": png_path.name if png_path else None,
            "layout_sidecar_ref": sidecar_path.name if sidecar_path else None,
        },
        "device_pt": {
            "width_pt": round(width_pt, 2),
            "height_pt": round(height_pt, 2),
            "device_size_source": size_source,
        },
        "metrics": {
            "text_box_count": len(text_boxes),
            "bbox_sources": bbox_source_counts,
            "overlap_pair_count": overlap_pair_count,
            "max_overlap_ratio": round(max_overlap_ratio, 4),
            "max_overlap_area_pt2": round(max_overlap_area, 2),
            "clip_count": clip_count,
            "min_font_size_pt": round(min_font_pt, 2) if min_font_pt is not None else None,
            "non_bg_ratio": non_bg_ratio,
            "luminance_std": lum_std,
            "unique_colors": unique_colors,
            "pdf_page_count": pdf_page_count,
            "pdf_raster_backend": pdf_raster_backend,
            "confirmed_blank_pages": confirmed_blank_pages,
        },
        "finding_counts": {
            "fail": fail_count,
            "warn": warn_count,
        },
        "findings": findings,
        "repair_loop_budget": {
            "max_auto_repair_rounds": max_auto_repair_rounds,
            "round_index": round_index,
        },
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m fenggaolab_org_medical_display_core.geometry_audit")
    parser.add_argument("--svg", type=Path, default=None)
    parser.add_argument("--sidecar", type=Path, default=None)
    parser.add_argument("--png", type=Path, default=None)
    parser.add_argument("--pdf", type=Path, default=None)
    parser.add_argument("--pdf-ref", type=str, default=None)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--max-rounds", type=int, default=2)
    parser.add_argument("--round-index", type=int, default=0)
    args = parser.parse_args(list(argv) if argv is not None else None)

    if not any(p is not None for p in (args.svg, args.sidecar, args.png, args.pdf)):
        parser.error("At least one of --svg, --sidecar, --png, or --pdf is required.")

    report = audit_geometry(
        svg_path=args.svg,
        sidecar_path=args.sidecar,
        png_path=args.png,
        pdf_path=args.pdf,
        pdf_ref=args.pdf_ref,
        max_auto_repair_rounds=args.max_rounds,
        round_index=args.round_index,
    )
    payload = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(payload, encoding="utf-8")
    sys.stdout.write(payload)
    return 1 if report["status"] == "fail" else 0


if __name__ == "__main__":
    raise SystemExit(main())
