from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import types

import pytest


def _load_participant_flow_module(monkeypatch: pytest.MonkeyPatch) -> types.ModuleType:
    root = Path(__file__).resolve().parents[1]
    target = (
        root
        / "packs"
        / "medical-display-core"
        / "src"
        / "fenggaolab_org_medical_display_core"
        / "illustration_shells"
        / "render_cohort_flow_figure"
        / "_participant_flow.py"
    )
    pkg_base = "fenggaolab_org_medical_display_core"
    for name in (
        pkg_base,
        f"{pkg_base}.shared",
        f"{pkg_base}.illustration_shells",
        f"{pkg_base}.illustration_shells.render_cohort_flow_figure",
    ):
        if name not in sys.modules:
            pkg = types.ModuleType(name)
            pkg.__path__ = []
            monkeypatch.setitem(sys.modules, name, pkg)
    common = types.ModuleType(f"{pkg_base}.shared.common")
    common.dump_json = lambda *args, **kwargs: None
    flow_layout = types.ModuleType(f"{pkg_base}.shared.flow_layout")
    flow_layout._flow_box_to_normalized = lambda *args, **kwargs: {}
    flow_layout._measure_flow_text_width_pt = lambda *args, **kwargs: 0.0
    flow_layout._wrap_flow_text_to_width = lambda *args, **kwargs: ()
    monkeypatch.setitem(sys.modules, common.__name__, common)
    monkeypatch.setitem(sys.modules, flow_layout.__name__, flow_layout)
    if importlib.util.find_spec("matplotlib") is None:
        mpl = types.ModuleType("matplotlib")
        mpl.use = lambda *args, **kwargs: None
        mpl.pyplot = types.ModuleType("matplotlib.pyplot")
        patches = types.ModuleType("matplotlib.patches")
        patches.FancyArrowPatch = object
        patches.FancyBboxPatch = object
        monkeypatch.setitem(sys.modules, "matplotlib", mpl)
        monkeypatch.setitem(sys.modules, "matplotlib.pyplot", mpl.pyplot)
        monkeypatch.setitem(sys.modules, "matplotlib.patches", patches)
    spec = importlib.util.spec_from_file_location(
        f"{pkg_base}.illustration_shells.render_cohort_flow_figure._participant_flow",
        target,
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    "figure_width_pt,side_margin_pt",
    [
        (1.0, 2.0),  # content_width_pt = -3.0
        (4.0, 2.0),  # content_width_pt = 0.0
    ],
)
def test_render_participant_flow_rejects_non_positive_content_width(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    figure_width_pt: float,
    side_margin_pt: float,
) -> None:
    module = _load_participant_flow_module(monkeypatch)
    with pytest.raises(ValueError, match="content_width_pt must be positive"):
        module._render_participant_flow(
            output_svg_path=tmp_path / "out.svg",
            output_png_path=tmp_path / "out.png",
            output_layout_path=tmp_path / "out.json",
            title="Flow",
            steps=[],
            exclusions=[],
            endpoint_inventory=[],
            design_panels=[],
            comparison_summary={},
            layout_override={},
            side_margin_pt=side_margin_pt,
            figure_width_pt=figure_width_pt,
            flow_main_fill="#fff",
            flow_main_edge="#000",
            flow_exclusion_fill="#fff",
            flow_exclusion_edge="#000",
            flow_primary_fill="#fff",
            flow_primary_edge="#000",
            flow_secondary_fill="#fff",
            flow_secondary_edge="#000",
            flow_context_fill="#fff",
            flow_context_edge="#000",
            flow_title_text="#000",
            flow_body_text="#000",
            flow_connector="#000",
            base_card_title_size=12.0,
            base_label_size=10.0,
            base_detail_size=9.0,
            base_secondary_linewidth=1.0,
            base_connector_linewidth=1.0,
            render_context_payload={},
            read_float=lambda override, key, default: float(override.get(key, default)),
        )
