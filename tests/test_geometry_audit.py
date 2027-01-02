"""Unit tests for pure-stdlib geometry_audit.v1 and 3-layer Dockerfile contracts."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import struct
import sys
import zlib

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = (
    REPO_ROOT
    / "packs"
    / "medical-display-core"
    / "src"
    / "fenggaolab_org_medical_display_core"
    / "geometry_audit.py"
)
PROFILE_PATH = REPO_ROOT / "packs" / "medical-display-core" / "renderer_dependency_profile.json"


def _load_geometry_audit():
    spec = importlib.util.spec_from_file_location("geometry_audit", MODULE_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _make_png(path: Path, width: int, height: int, *, uniform: bool = False) -> Path:
    """Write a minimal valid 8-bit RGB PNG using pure stdlib struct + zlib."""
    rows = bytearray()
    for y in range(height):
        rows.append(0)  # filter type 0
        for x in range(width):
            if uniform:
                rows.extend((255, 255, 255))
            elif width // 4 <= x <= (3 * width) // 4 and height // 4 <= y <= (3 * height) // 4:
                rows.extend((24, 92, 168))
            else:
                rows.extend((255, 255, 255))

    def chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(rows))) + chunk(b"IEND", b"")
    path.write_bytes(png)
    return path


def test_valid_figure_passes_without_authority(tmp_path: Path) -> None:
    ga = _load_geometry_audit()
    svg = tmp_path / "valid.svg"
    svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="518.4pt" height="360pt" viewBox="0 0 518.4 360">'
        '<rect x="50" y="40" width="400" height="240" fill="#eef4fa" stroke="#185ca8"/>'
        '<text id="title" x="250" y="25" font-size="12" text-anchor="middle">Survival Curve</text>'
        '<text id="xlab" x="250" y="325" font-size="10" text-anchor="middle">Months</text>'
        '<text id="tick_1" x="80" y="298" font-size="9" text-anchor="middle">0</text>'
        '<text id="tick_2" x="250" y="298" font-size="9" text-anchor="middle">12</text>'
        '<text id="tick_3" x="420" y="298" font-size="9" text-anchor="middle">24</text>'
        "</svg>",
        encoding="utf-8",
    )
    png = _make_png(tmp_path / "valid.png", 64, 48, uniform=False)
    report = ga.audit_geometry(svg_path=svg, png_path=png)
    assert report["schema_version"] == "geometry_audit.v1"
    assert report["status"] == "pass"
    assert report["finding_counts"] == {"fail": 0, "warn": 0}
    assert report["authority"] is False
    assert report["publication_ready"] is False
    assert report["can_create_typed_blocker"] is False


def test_overlapping_labels_fail_with_structured_fix(tmp_path: Path) -> None:
    ga = _load_geometry_audit()
    svg = tmp_path / "overlap.svg"
    svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="360pt" height="240pt" viewBox="0 0 360 240">'
        '<text id="axis_tick_1" x="120" y="180" font-size="10">Baseline Group A</text>'
        '<text id="axis_tick_2" x="128" y="181" font-size="10">Baseline Group B</text>'
        "</svg>",
        encoding="utf-8",
    )
    report = ga.audit_geometry(svg_path=svg)
    assert report["status"] == "fail"
    overlaps = [f for f in report["findings"] if f["rule_id"] == "text_bbox_overlap"]
    assert overlaps
    assert overlaps[0]["severity"] == "fail"
    assert overlaps[0]["suggested_fix"]["action"] == "rotate_or_thin_ticks"


def test_canvas_clip_detected(tmp_path: Path) -> None:
    ga = _load_geometry_audit()
    svg = tmp_path / "clipped.svg"
    svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="200pt" height="150pt" viewBox="0 0 200 150">'
        '<text id="right_label" x="180" y="75" font-size="11">Long clipped label text</text>'
        "</svg>",
        encoding="utf-8",
    )
    report = ga.audit_geometry(svg_path=svg)
    assert report["status"] == "fail"
    clips = [f for f in report["findings"] if f["rule_id"] == "canvas_clip"]
    assert clips
    assert clips[0]["suggested_fix"]["action"] == "expand_canvas_margin"


def test_small_font_under_6pt_fails_including_transform_scale(tmp_path: Path) -> None:
    ga = _load_geometry_audit()
    svg = tmp_path / "small_font.svg"
    svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="300pt" height="200pt" viewBox="0 0 300 200">'
        '<g transform="scale(0.5)">'
        '<text id="tiny_note" x="100" y="100" font-size="10">Too small</text>'
        "</g>"
        "</svg>",
        encoding="utf-8",
    )
    report = ga.audit_geometry(svg_path=svg)
    assert report["status"] == "fail"
    small = [f for f in report["findings"] if f["rule_id"] == "min_font_size_violation"]
    assert small
    assert small[0]["measured"]["font_size_pt"] < 6.0
    assert small[0]["suggested_fix"]["action"] == "increase_font_size"


def test_blank_monochrome_png_and_xxe_rejected(tmp_path: Path) -> None:
    ga = _load_geometry_audit()
    blank_png = _make_png(tmp_path / "blank.png", 64, 48, uniform=True)
    report = ga.audit_geometry(png_path=blank_png)
    assert report["status"] == "fail"
    blanks = [f for f in report["findings"] if f["rule_id"] == "blank_or_monochrome_collapse"]
    assert blanks
    assert blanks[0]["suggested_fix"]["action"] == "check_render_payload"

    xxe_svg = tmp_path / "xxe.svg"
    xxe_svg.write_text('<!DOCTYPE svg [<!ENTITY x "boom">]><svg></svg>', encoding="utf-8")
    with pytest.raises(ValueError, match="DOCTYPE|ENTITY"):
        ga.audit_geometry(svg_path=xxe_svg)


def test_svg_fallback_when_optional_backends_absent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ga = _load_geometry_audit()
    monkeypatch.setattr(ga, "_load_optional_pil_imagefont", lambda: None)
    monkeypatch.setattr(ga, "_load_optional_fitz", lambda: None)
    svg = tmp_path / "fallback.svg"
    svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="360pt" height="240pt" viewBox="0 0 360 240">'
        '<text id="title" x="180" y="30" font-size="12" text-anchor="middle">Fallback Title</text>'
        "</svg>",
        encoding="utf-8",
    )
    report = ga.audit_geometry(svg_path=svg)
    assert report["status"] == "pass"
    assert report["bbox_source"] == "svg_fallback"
    assert report["metrics"]["bbox_sources"] == {"svg_fallback": 1}
    assert report["metrics"]["confirmed_blank_pages"] == []
    assert report["metrics"]["pdf_raster_backend"] is None


def test_svg_fontconfig_bbox_measurement_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ga = _load_geometry_audit()
    fake_font_file = tmp_path / "FakeSans.ttf"
    fake_font_file.write_bytes(b"fake")
    ga._FONT_PATH_CACHE.clear()
    ga._PIL_FONT_CACHE.clear()

    class _FakeFont:
        def getbbox(self, text: str, anchor: str = "ls"):
            assert anchor == "ls"
            return (0, -52, len(text) * 34, 14)

    class _FakeImageFont:
        @staticmethod
        def truetype(path: str, size: int):
            assert path == str(fake_font_file)
            assert size == 64
            return _FakeFont()

    monkeypatch.setattr(ga, "_load_optional_pil_imagefont", lambda: _FakeImageFont)
    monkeypatch.setattr(ga, "_resolve_fontconfig_path", lambda *_a, **_kw: str(fake_font_file))
    svg = tmp_path / "fontconfig.svg"
    svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="400pt" height="200pt" viewBox="0 0 400 200">'
        '<text id="axis_lbl" x="100" y="100" font-family="Liberation Sans" font-size="10">Survival</text>'
        "</svg>",
        encoding="utf-8",
    )
    report = ga.audit_geometry(svg_path=svg)
    assert report["status"] == "pass"
    assert report["bbox_source"] == "svg_fontconfig"
    assert report["metrics"]["bbox_sources"] == {"svg_fontconfig": 1}


def test_pymupdf_pdf_72dpi_blank_page_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ga = _load_geometry_audit()
    pdf_path = tmp_path / "mixed.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\n%fake\n")

    class _FakeRect:
        width = 360.0
        height = 240.0

    class _FakePixmap:
        def __init__(self, *, blank: bool) -> None:
            self.width = 16
            self.height = 16
            self.n = 3
            self.stride = 16 * 3
            buf = bytearray()
            for y in range(self.height):
                for x in range(self.width):
                    if not blank and 4 <= x <= 11 and 4 <= y <= 11:
                        buf.extend((20, 80, 160))
                    else:
                        buf.extend((255, 255, 255))
            self.samples = bytes(buf)

    class _FakePage:
        def __init__(self, blank: bool) -> None:
            self._blank = blank
            self.rect = _FakeRect()

        def get_pixmap(self, **_kwargs):
            return _FakePixmap(blank=self._blank)

    class _FakeDoc:
        needs_pass = False
        page_count = 2

        def load_page(self, idx: int):
            return _FakePage(blank=(idx == 0))

        def close(self) -> None:
            pass

    class _FakeFitz:
        csRGB = "RGB"

        @staticmethod
        def Matrix(sx: float, sy: float):
            return (sx, sy)

        @staticmethod
        def open(_path: str):
            return _FakeDoc()

    monkeypatch.setattr(ga, "_load_optional_fitz", lambda: _FakeFitz)
    report = ga.audit_geometry(pdf_path=pdf_path)
    assert report["status"] == "fail"
    assert report["metrics"]["pdf_page_count"] == 2
    assert report["metrics"]["pdf_raster_backend"] == "pymupdf_72dpi"
    assert report["metrics"]["confirmed_blank_pages"] == [1]
    blanks = [f for f in report["findings"] if f["rule_id"] == "blank_or_monochrome_collapse"]
    assert len(blanks) == 1
    assert blanks[0]["bbox_source"] == "pdf_pymupdf_72dpi"
    assert blanks[0]["element_ids"] == ["pdf_page_1"]


def test_dockerfiles_bind_all_profiles_and_offline_policy() -> None:
    core = (REPO_ROOT / "docker" / "opl-sci-core.Dockerfile").read_text(encoding="utf-8")
    biomed = (REPO_ROOT / "docker" / "opl-sci-biomed.Dockerfile").read_text(encoding="utf-8")
    slides = (REPO_ROOT / "docker" / "opl-sci-slides.Dockerfile").read_text(encoding="utf-8")

    for text in (core, biomed, slides):
        assert 'network-access="false"' in text
        assert 'package-install-allowed="false"' in text
        assert 'authority="false"' in text
    assert "OPL_PACKAGE_INSTALL_DURING_RENDER_ALLOWED=false" in core
    assert "fonts-noto-cjk" in core
    assert "fc-cache" in core
    assert "libtiff5" not in core
    assert "libtiff6" in core
    assert "r-cran-jsonlite" in core
    assert "r-cran-ggplot2" in core
    assert "r-cran-survival" in core
    assert "CORE_IMAGE=ghcr.io/gaofeng21cn/opl-sci-core:v1" in biomed
    assert "CORE_IMAGE=ghcr.io/gaofeng21cn/opl-sci-core:v1" in slides
    assert "remotes::install_url" in biomed
    assert "remotes::install_github" not in biomed
    assert "OPL_MEDICAL_DISPLAY_CORE_ROOT=/opt/opl-sci/medical-display-core" in biomed
    assert "chromium --version" in slides
    assert "weasyprint --version" in slides
    assert "pdftoppm -v" in slides
    assert "rsvg-convert --version" in slides

    profiles = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))["profiles"]
    for entry in profiles:
        assert entry["profile_id"] in biomed
        for pkg in entry.get("language_packages", {}).get("r", []):
            name = pkg["name"] if isinstance(pkg, dict) else pkg
            assert name in (core + "\n" + biomed), f"Missing R package {name} in Dockerfiles"
