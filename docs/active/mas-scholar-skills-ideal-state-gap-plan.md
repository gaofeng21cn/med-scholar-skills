# MAS Scholar Skills Active Gaps

Owner: `One Person Lab`
Purpose: `single_active_truth_plan`
State: `active_plan`
Machine boundary: Human-readable remaining gaps and their acceptance evidence. Package identity, exports, module ids, authority flags, gallery bytes, installed-package currentness, and consuming-domain decisions remain in contracts, source, manifests, OPL package readback, repo-native verification, and MAS/domain owner surfaces.

The target these gaps are measured against is owned by the
[operating model](../mas-scholar-skills-operating-model.md), the
[no-authority boundary](../no-authority-boundary.md) and the
[capability catalog](../capability-modules.md); machine truth wins over all
three. This file lists only what those references cannot yet prove.

## Open Gaps

| Gap | Acceptance evidence | Owner |
| --- | --- | --- |
| Owner GHCR `latest-stable` publication | A fresh owner publication returns the released bytes and binds their immutable reference | Package owner |
| Multi-arch `opl-sci-{core,biomed,slides}` OCI build, push, and digest pinning | `docker buildx` builds and pushes `linux/amd64` + `linux/arm64` manifests from `docker/opl-sci-*.Dockerfile` (`libtiff6` Bookworm baseline) and locks immutable `sha256` digests for `profile_sha256` Early Cutoff and `opl-fleet` sandbox consumption | Package owner |
| In-container PyMuPDF 72dpi rasterization & `fontconfig` exact bbox enhancements | `geometry_audit.py` preserves zero-dependency stdlib fast-lane behavior while optional container-native PyMuPDF 72 dpi PDF rasterization and `fontconfig` (`svg_fontconfig`) exact text metrics pass regression in `opl-sci-core` | Package owner |
| Installed and callable carrier readback | Fresh OPL package readback from the actual configured carrier proves identity presence and required capability callability | Package owner together with the platform carrier |
| MAS and MAG required-profile adoption | Each consumer reports its required dependency edge as satisfied from a live install, not from source, projection or documentation | MAS and MAG owners |
| Gallery and renderer currentness (`scripts/verify.sh render`) | A fresh `scripts/verify.sh render` or `full` lane in an environment (or `opl-sci-biomed` container) with the declared renderer dependencies | Package owner |

## Outside This Repository

Paper artifact quality, owner acceptance, fundability, quality or export
verdicts, submission readiness and publication readiness are owned by MAS, MAG
or the consuming domain owner. No document, contract, gallery snapshot or
repository test here can close them.

## Foldback

Durable operating and external-discovery facts belong in the
[operating model](../mas-scholar-skills-operating-model.md), invariant facts in
the [no-authority boundary](../no-authority-boundary.md), catalog facts in
[capability modules](../capability-modules.md),
[scientific display container & geometry audit SSOT](../scientific-display-container-and-geometry-audit-ssot.md),
and display quality-floor boundaries in the
[display gallery](../gallery/display-gallery.md). Completed work, dated
tranches and execution transcripts stay in Git history.
