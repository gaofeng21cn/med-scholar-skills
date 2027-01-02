# 科学展示分层镜像与 0-Token 几何布局审计 SSOT

Owner: `One Person Lab`
Purpose: `scientific_display_container_and_geometry_audit_ssot`
State: `dual_arch_images_published_and_verified`（Stage 1 PR `#34` / `265c126` 冻结 SSOT、Stage 2 PR `#35` / `2552e60` 落地 `geometry_audit.v1` 纯标准库基线与 3 份 `docker/opl-sci-*.Dockerfile`；本阶段已完成 `geometry_audit.py` PyMuPDF 72 dpi + `fontconfig` 增强、Bookworm 预编译 R 二进制优化、`opl-sci-{core,biomed,slides}` 双架构 `linux/amd64` + `linux/arm64` 镜像推送与不可变摘要锁定（`docker/image-digests.v1.json`），并通过 `--network none --read-only` 容器内全 10 Profile + 几何审计 + R 回归测试验收）
Machine boundary: 当前可执行真相归 `packs/medical-display-core/renderer_dependency_profile.json`、`packs/medical-display-core/rlib/medicaldisplaycore/evidence_renderer/layouts.R`、`packs/medical-display-core/src/fenggaolab_org_medical_display_core/live_regression.py`、`packs/medical-display-core/src/fenggaolab_org_medical_display_core/geometry_audit.py`、`docker/opl-sci-{core,biomed,slides}.Dockerfile` 与 `docker/image-digests.v1.json`。镜像规范与几何审计器均严格保持 `authority = false`、`publication_ready = false`、`can_create_typed_blocker = false`，不写领域真理、owner receipt 或 typed blocker。

本文定义 `OPL Scientific Computer`（`opl.scientific_computer.v1`，见 `one-person-lab/docs/specs/scientific-agent-computer.md`）在展示层的两大核心标准：
1. **3 层双架构（`linux/arm64` / `linux/amd64`）只读科学镜像规范**；
2. **0-Token 确定性 SVG / R `grid` 几何布局审计器（`geometry_audit.v1`）** 的算法、红线阈值与结构化修复建议 Schema。

## 已落地 vs 目标态

| 能力面 | 状态 | 对应仓库位置 / 落地依据 |
| --- | --- | --- |
| R/ggplot2 依赖 Profile（10 个具名 Profile） | 已落地（基线） | `packs/medical-display-core/renderer_dependency_profile.json` |
| Layout Sidecar 输出与结构检查 | 已落地（基线） | `evidence_renderer/layouts.R`（`build_layout_sidecar()`）与 `live_regression.py`（`_inspect_layout()`） |
| 72 dpi 渲染页空白页检测与 SVG 元素检查 | 已落地（基线） | `live_regression.py`（`72_dpi_full_page_rgb_uniformity`、`_inspect_svg()`） |
| 3 层 OCI 只读科学镜像 Dockerfile 清单（含 Bookworm `libtiff6` 修复） | 已落地（PR `#35` / `2552e60` + 收尾修复） | `docker/opl-sci-{core,biomed,slides}.Dockerfile`、`tests/test_geometry_audit.py` |
| `geometry_audit.v1` 纯标准库碰撞/裁切/字号/空白崩溃审计器与回归测试 | 已落地（PR `#35` / `2552e60`） | `packs/medical-display-core/src/fenggaolab_org_medical_display_core/geometry_audit.py`、`tests/test_geometry_audit.py` |
| `opl-sci-{core,biomed,slides}` 双架构（`linux/amd64` + `linux/arm64`）`docker buildx` 构建推送与 digest 锁定 | 已落地 | 见 §1.5 与 `docker/image-digests.v1.json`；三层镜像均已推送 GHCR `v1`/`latest` 并记录不可变多架构 index digest 与分平台 digest |
| 镜像内 PyMuPDF 72dpi PDF 光栅化与 `fontconfig` 精确文本 bbox 度量增强 | 已落地 | `geometry_audit.py` 保留纯标准库零依赖回退（`bbox_source: "svg_fallback"`）；存在 `PIL.ImageFont` + `fc-match` 时输出 `bbox_source: "svg_fontconfig"`，存在 `fitz`（PyMuPDF）且传入 `--pdf`/`pdf_ref` 时输出 `metrics.pdf_raster_backend: "pymupdf_72dpi"` 与 `metrics.confirmed_blank_pages[]` |
| `--network none --read-only` 容器内 10 R Profile、几何审计与 R 回归实测 | 已落地 | 在 `opl-sci-biomed@sha256:0bfb74e284982c66bd5c661431e023192536999cd1f86892488c35ba6da21bba` 内通过 17 个 R 包（含 10 Profile + `survival` + `svglite` + `ggconsort` 5 导出符号）、`svg_fontconfig` + PyMuPDF 72 dpi 空白页扫描、`test_cohort_flow_heading_overrides.R` 与 `test_render_session.R` |
| 宿主全量画廊 `scripts/verify.sh render` | 仍待补跑（按需） | 见 §4 与 [Active gaps](./active/mas-scholar-skills-ideal-state-gap-plan.md) |

## 1. 三层双架构只读科学镜像规范

所有镜像均以不可变双架构 OCI manifest（`linux/arm64` + `linux/amd64`）发布，运行期强制 `--read-only`、`--network none` 与 `opl-fleet run --isolation sandbox --network none --profile <profile_id|image>`（默认后端约束见 `opl-flow`）。镜像构建期锁定全部依赖版本与 SHA-256 摘要，计算所得 digest 作为 `opl.scientific_computer.v1` Early Cutoff 缓存键中的 `profile_sha256` 组成部分。

### 1.1 层级拓扑

| 层级 | 镜像 Profile ID | 基础镜像 | 绑定依赖范围 | 主要消费方 |
| --- | --- | --- | --- | --- |
| Layer 1 | `opl-sci-core` | 锁定精简 Linux（双架构） | Python 科学核心（`numpy`、`pandas`、`scipy`、`pillow`、`pymupdf`、`defusedxml`/`lxml`）+ 最小 R 栈（`Rscript`、`jsonlite`、`ggplot2`、`ggsci`、`grid`）+ 出版级中英文字体 + `geometry_audit.v1` 审计器 | 全部标准智能体（`MAS`、`MAG`、`SlideForge`、`BookForge`、`CapitalCompass`） |
| Layer 2 | `opl-sci-biomed` | 继承 `opl-sci-core` | 完整绑定 `packs/medical-display-core/renderer_dependency_profile.json` 全部 10 个 R 专业 Profile（见 §1.2）及临床/组学 Python 辅助包 | `MAS`、`MAG` |
| Layer 3 | `opl-sci-slides` | 继承 `opl-sci-core` | 无头排版与幻灯片/书籍合成引擎（Chromium/矢量排版工具、PDF/PPTX 导出器与完整中英排版字体集） | `SlideForge`、`BookForge`、`CapitalCompass` |

### 1.2 与 `renderer_dependency_profile.json` 的精确绑定

`opl-sci-biomed` 必须完整预装以下 10 个在册 Profile 所需的 R 包与导出符号（构建期安装并验证，运行期零联网）：

| Profile ID | 绑定关键 R 包 | 归属镜像层 |
| --- | --- | --- |
| `r_ggplot2_evidence_subprocess_v1` | `jsonlite`、`ggplot2`、`ggsci`、`grid` | `opl-sci-core`（L1） |
| `r_ggplot2_maftools_oncoplot_v1` | L1 + `maftools` | `opl-sci-biomed`（L2） |
| `r_ggplot2_ggradar_profile_v1` | L1 + `ggradar` | `opl-sci-biomed`（L2） |
| `r_ggplot2_alluvial_transition_v1` | L1 + `ggalluvial` | `opl-sci-biomed`（L2） |
| `r_ggplot2_ggconsort_reporting_flow_v1` | L1 + `dplyr`、`ggconsort`（`>= 0.1.0`，含 `cohort_start`、`consort_box_add`、`consort_arrow_add`、`create_consort_data`、`theme_consort`） | `opl-sci-biomed`（L2） |
| `r_ggplot2_survival_layout_v1` | L1 + `patchwork` | `opl-sci-biomed`（L2） |
| `r_ggplot2_baseline_table_v1` | L1 + `gridExtra` | `opl-sci-biomed`（L2） |
| `r_ggplot2_heatmap_v1` | L1 + `ComplexHeatmap`、`circlize` | `opl-sci-biomed`（L2） |
| `r_ggplot2_tsne_v1` | L1 + `Rtsne` | `opl-sci-biomed`（L2） |
| `r_ggplot2_umap_v1` | L1 + `uwot` | `opl-sci-biomed`（L2） |

### 1.3 出版级中英文字体规范

`opl-sci-core` 与派生镜像必须内置并重建 `fontconfig` 缓存（运行期禁止联网下载字体），确保无豆腐块与跨架构（`arm64`/`amd64`）文本度量一致：
- **西文无衬线 / 衬线 / 等宽**：`Liberation Sans` / `Liberation Serif` / `DejaVu Sans Mono`（或度量兼容的开源等效字体）；
- **中文无衬线 / 衬线**：`Noto Sans CJK SC` 与 `Noto Serif CJK SC`（或 `Source Han Sans/Serif SC` 锁定版本）；
- **R / Cairo / PDF 设备一致性**：预设 `LANG=C.UTF-8`、`LC_ALL=C.UTF-8` 与固定 `fc-cache` 索引路径；缺字或静默回退导致未知字形宽度时，构建校验必须失败。

### 1.4 强制运行期红线

对齐 `renderer_dependency_profile.json` 中 `run_context_requirements` 与 `authority_boundary`：
- `--network none`（`network_access_during_render: false`）；
- `package_install_during_render_allowed: false`（`renderer_code_must_not_install_packages: true`）；
- `binary_path_handoff_required: true`、`r_lib_path_required: true`、`session_info_required_in_receipt: true`；
- 容器根文件系统只读（`--read-only`），唯一可写目录为 `/work/figures`（Display 阶段）与 `/work/scratch`；`Rplots.pdf` 等意外副作用文件不得污染只读目录或仓库源码。
- Display 阶段严禁挂载 `/data/raw`，仅只读挂载 `/work/derived/<analysis_hash>/` 读取已脱敏 `panel_data.json`（`panel_data.v1`）。

### 1.5 已发布双架构不可变镜像摘要（`docker/image-digests.v1.json`）

基于 `python:3.12-slim-bookworm` 与 Debian Bookworm 预编译 R/Bioconductor 二进制构建（`opl-sci-core` 内置 `r-cran-*` + `ggsci` 与 Liberation/DejaVu/Noto CJK SC 字体，`opl-sci-biomed` 继承锁定 digest 的 `opl-sci-core` 并安装 `maftools`、`ComplexHeatmap`、`svglite` 及 `remotes::install_url` GitHub 归档 `ggradar`/`ggconsort` 与 `/opt/opl-sci/medical-display-core/`，`opl-sci-slides` 继承锁定 digest 的 `opl-sci-core` 并通过 Chromium/WeasyPrint/`python-pptx`/`pdftoppm`/`rsvg-convert` 构建期自检）：

| 镜像 Profile | Multi-arch OCI Index Digest (`linux/amd64` + `linux/arm64`) | `linux/amd64` Digest | `linux/arm64` Digest |
| --- | --- | --- | --- |
| `ghcr.io/gaofeng21cn/opl-sci-core:v1` | `sha256:88d0c685bd22651674985a59b621aaa5b1117ed19744f2b77acdc10e2e93022a` | `sha256:11625e3c0a54d063490e64a8cb4bab896792ae72ab3b48295d1b60d5062cf722` | `sha256:506a1970a02a630bbe0e89b74b1e7a64850c3984e6ee18690004c2e2cc0c013c` |
| `ghcr.io/gaofeng21cn/opl-sci-biomed:v1` | `sha256:0bfb74e284982c66bd5c661431e023192536999cd1f86892488c35ba6da21bba` | `sha256:8c6cacb8244c496bdf7a2c708a40eb14047c71578d190accc5a618fcf81edce1` | `sha256:0d04576163cb8ffb9c1f98a2c999e8160f6952344a1a5fc5d8d5923d1088ee54` |
| `ghcr.io/gaofeng21cn/opl-sci-slides:v1` | `sha256:b5c0fead883112ab220d1529a6e6d537e326f0e5f0e0f7e1f7ae00b1ef5a0eef` | `sha256:519a653c335ae3f780e37cbed75b6a2575e8f3a3d64e754d9fc2d6523aec4ebb` | `sha256:2173becec96c2e697995f4a9bf06ca7eb146a4df84d55e6c11e1b749f46ea7f2` |

> `docker/image-digests.v1.json` 严格保留 `authority: false`、`publication_ready: false`、`can_create_typed_blocker: false`，仅作为消费方 `profile_sha256` Early Cutoff 与离线容器拉取的不可变引用。

## 2. 0-Token 确定性几何布局审计器（`geometry_audit.v1`）

审计器在零 LLM Token、纯本地 CPU 条件下检查渲染产物的几何与视觉完整性。与本仓 [No-Authority Boundary](./no-authority-boundary.md) 一致，审计报告是**非权威执行检查信号**（`authority: false`、`publication_ready: false`、`can_create_typed_blocker: false`），不能替代独立人工/LLM 视觉审阅或消费方 owner receipt。

### 2.1 输入表面与坐标统一

1. **`SVG` XML 树**：解析元素层级、变换矩阵（`transform`）、`viewBox`、`clipPath` / `overflow`、`text` / `tspan` 字体属性与文字内容（禁止外部实体解析）。
2. **`layout_sidecar.json`**：兼容现有 `build_layout_sidecar()` 输出的 `template_id`、`device`（`{x0, y0, x1, y1}`）、`layout_boxes[]`、`panel_boxes[]`、`guide_boxes[]`、`metrics`、`render_context`、`style_profile`；可选扩展 `device_physical`（`{width_in, height_in}`）与 `text_boxes[]`（来自 R `grid` grob 精确文字度量）。
3. **栅格渲染图**：优先使用 `PNG` 成品；若仅输出 `PDF`，则通过 PyMuPDF 以 `72 dpi` 光栅化每页（与 `live_regression.py` 的 `72_dpi_full_page_rgb_uniformity` 保持一致）。

所有向量/布局坐标统一换算到物理磅值坐标系 `[0, width_pt] × [0, height_pt]`（`1 in = 72 pt`；归一化 sidecar 坐标乘以 `width_pt` / `height_pt`；缺失显式尺寸时从 `viewBox` 或默认 `7.2 × 5.0 in` 推算并在报告中标注 `device_size_source`）。

### 2.2 确定性检测规则与红线阈值

| 规则 ID | 检测内容与精确算法 | `warn` 阈值 | `fail` 红线阈值 |
| --- | --- | --- | --- |
| `invalid_geometry` | 复用 `_inspect_layout()` 检查：坐标非有限（`NaN`/`Inf`）、`x1 < x0` 或 `y1 < y0`、`device`/`panel_boxes` 零面积、缺失任何有效 box | — | 任一命中即 `fail` |
| `text_bbox_overlap` | 对同一面板/页面内的非空、非完全重合重复绘制文本包围盒两两计算交集面积 `A_int = area(A ∩ B)`（`pt²`）与重叠比例 `r = A_int / min(area(A), area(B))`；同时检查 `layout_boxes`（标题/轴标题）与 `panel_boxes`/`guide_boxes`（图例/色条）的交叉重叠 | `0.05 <= r < 0.15` 或 `2.0 <= A_int < 6.0 pt²`（文本间） | `r >= 0.15` 或 `A_int >= 6.0 pt²`（文本间）；坐标轴刻度/数据标签冲突时 `r >= 0.10` 即 `fail`；标题与主图/图例交叉重叠 `r >= 0.05` 即 `fail` |
| `canvas_clip` | 检查每个文本/标签/面板/图例 bbox 相对于画布 `[0, W] × [0, H]` 或祖先 `clipPath` 裁剪框的越界深度 `d_clip`（`pt`）；对无越界但紧贴边缘 `< 1.0 pt` 的非装饰标签记提示 | `0.5 < d_clip <= 1.0 pt`（或非文本描边轻微越界） | 任意文本/关键数据标签 `d_clip > 1.0 pt`，或被 `clipPath` 截断导致可见面积 `< 95%` |
| `min_font_size_violation` | 解析有效物理字号 `pt_eff = font_size_pt * min(hypot(a, b), hypot(c, d)) * scale_viewbox_to_pt`（`a,b,c,d` 为累积仿射变换矩阵分量）；区分正文/轴标题/刻度/数据标签 | `6.0 <= pt_eff < 7.0 pt` | 任意可见文本 `pt_eff < 6.0 pt`（红线硬门槛） |
| `blank_or_monochrome_collapse` | 计算 `PNG` / `72 dpi` `PDF` 页的全图亮度标准差 `lum_std`、相对背景色（`ΔRGB <= 3`）的非背景像素占比 `non_bg_ratio` 与唯一颜色数 `unique_colors` | `0.002 <= non_bg_ratio < 0.01`（`sparse_canvas`） | `unique_colors <= 1` 或 `non_bg_ratio < 0.002` 或 `lum_std < 1.0` |

补充确定性细则：
- **零 Token 文本 bbox 近似与优先序**：若 `layout_sidecar.json` 包含 R `grid::stringWidth`/`stringHeight` 实测 `text_boxes[]`，优先使用实测值；SVG 回退解析时采用镜像内置 `fontconfig` 真实字体度量计算包围盒，禁止使用“固定字符宽度估算”作为唯一红线依据而不标注 `bbox_source: "svg_fallback"`。
- **空白页与多页 PDF**：逐页检查并在 `metrics.confirmed_blank_pages[]` 汇总页码，与现有 `live_regression.py` 语义一致。
- **确定性排序**：`findings[]` 必须按 `(severity desc, rule_id asc, element_ids asc)` 排序，确保同输入跨 `arm64`/`amd64` 产出一致报告。

### 2.3 `geometry_audit.v1` 输出 Schema 与修复建议

```json
{
  "schema_version": "geometry_audit.v1",
  "status": "fail",
  "authority": false,
  "publication_ready": false,
  "can_create_typed_blocker": false,
  "target_refs": {
    "svg_ref": "figures/fig2_survival.svg",
    "pdf_ref": "figures/fig2_survival.pdf",
    "png_ref": "figures/fig2_survival.png",
    "layout_sidecar_ref": "figures/fig2_survival.layout_sidecar.json"
  },
  "device_pt": {
    "width_pt": 518.4,
    "height_pt": 360.0,
    "device_size_source": "layout_sidecar.device_physical"
  },
  "metrics": {
    "text_box_count": 42,
    "overlap_pair_count": 1,
    "max_overlap_ratio": 0.28,
    "max_overlap_area_pt2": 14.6,
    "clip_count": 1,
    "min_font_size_pt": 5.4,
    "non_bg_ratio": 0.143,
    "luminance_std": 28.5,
    "unique_colors": 194,
    "confirmed_blank_pages": []
  },
  "finding_counts": {
    "fail": 2,
    "warn": 0
  },
  "findings": [
    {
      "finding_id": "ga_0001",
      "rule_id": "text_bbox_overlap",
      "severity": "fail",
      "element_ids": ["axis_x_tick_3", "axis_x_tick_4"],
      "bbox_source": "grid_sidecar",
      "bbox_pt": {"x0": 210.4, "y0": 24.0, "x1": 248.2, "y1": 36.5},
      "measured": {"overlap_ratio": 0.28, "overlap_area_pt2": 14.6},
      "threshold": {"warn_ratio": 0.05, "fail_ratio": 0.15, "fail_area_pt2": 6.0},
      "suggested_fix": {
        "action": "rotate_or_thin_ticks",
        "target": "axis_x_ticks",
        "params": {"angle_deg": 30, "min_tick_spacing_pt": 18.0},
        "rationale": "x-axis tick labels overlap by 28% (14.6 pt2)."
      }
    },
    {
      "finding_id": "ga_0002",
      "rule_id": "min_font_size_violation",
      "severity": "fail",
      "element_ids": ["at_risk_cell_01"],
      "bbox_source": "svg_fontconfig",
      "bbox_pt": {"x0": 62.0, "y0": 10.2, "x1": 80.5, "y1": 15.6},
      "measured": {"font_size_pt": 5.4},
      "threshold": {"warn_pt": 7.0, "fail_pt": 6.0},
      "suggested_fix": {
        "action": "increase_font_size",
        "target": "at_risk_table",
        "params": {"min_font_size_pt": 6.5, "expand_bottom_margin_pt": 12.0},
        "rationale": "Effective rendered font size 5.4 pt is below the 6.0 pt floor."
      }
    }
  ],
  "repair_loop_budget": {
    "max_auto_repair_rounds": 2,
    "round_index": 0
  }
}
```

允许的 `suggested_fix.action` 枚举（供消费方 Display 阶段确定性消费，不得触发 Analysis 重算）：
- `rotate_or_thin_ticks`：旋转或抽稀坐标轴刻度标签；
- `increase_font_size`：提升最小字号至 `>= 6.5 pt` 并按需扩大边距；
- `expand_canvas_margin`：扩大画布对应方向边距（`top` / `right` / `bottom` / `left`）；
- `relocate_legend`：移动图例至底部/顶部/外部留白区域；
- `wrap_label`：按目标字符宽度换行长标签，严禁省略号截断语义；
- `repel_data_labels`：启用排斥布局调整数据点标注；
- `check_render_payload`：命中空白/单色崩溃时提示核查绘图数据范围、设备开启/关闭顺序或字体渲染故障。

## 3. 与上游/消费方契约衔接

- **上游执行底座**：`one-person-lab/docs/specs/scientific-agent-computer.md`（`opl.scientific_computer.v1`）与 `opl-flow/docs/fleet-sandbox-and-gateway-ssot.md`（`opl-fleet run --isolation sandbox --network none --profile <id>`）。
- **消费方回执**：`med-autoscience/docs/runtime/scientific_computer_execution_ssot.md` 将 `geometry_audit.v1` 摘要写入 `execution.receipt.json` 的 `geometry_audit` 字段；`status: "fail"` 时仅重跑 Display 阶段（Early Cutoff 保留 `analysis_cache_hit: true`）。
- **本仓边界**：[No-Authority Boundary](./no-authority-boundary.md)、[Medical Display Pack README](../packs/medical-display-core/README.md) 与 [Active gaps](./active/mas-scholar-skills-ideal-state-gap-plan.md)。

## 4. 后续演进与补测计划

1. **宿主与容器全量画廊 `scripts/verify.sh render` 回归**：在需要验证全部 50+ 画廊模板与 `live_regression.py` 端到端像素基线时，基于 `ghcr.io/gaofeng21cn/opl-sci-biomed@sha256:0bfb74e284982c66bd5c661431e023192536999cd1f86892488c35ba6da21bba` 或完整本机 R 环境执行 `scripts/verify.sh render` / `full`（详见 [Active gaps](./active/mas-scholar-skills-ideal-state-gap-plan.md)）。
2. **`opl-sci-core` 依赖升级与定期重建**：后续若升级基础镜像或 `geometry_audit.py`（如迁移 `import fitz` 至 `import pymupdf`），同步重跑双架构 `docker buildx` 并更新 `docker/image-digests.v1.json`。
