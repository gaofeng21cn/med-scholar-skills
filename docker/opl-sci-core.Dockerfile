# Layer 1: opl-sci-core (dual-arch linux/arm64 + linux/amd64)
# Base read-only scientific execution and display image.
# Strictly offline at runtime (--network none) with zero runtime package installs.

ARG BASE_IMAGE=python:3.12-slim-bookworm
FROM ${BASE_IMAGE}

LABEL org.opencontainers.image.title="opl-sci-core" \
      org.opencontainers.image.description="Layer 1 read-only scientific core image for opl.scientific_computer.v1" \
      org.opl.scientific-computer.schema="opl.scientific_computer.v1" \
      org.opl.scientific-computer.layer="core" \
      org.opl.scientific-computer.profiles="r_ggplot2_evidence_subprocess_v1" \
      org.opl.scientific-computer.network-access="false" \
      org.opl.scientific-computer.package-install-allowed="false" \
      org.opl.scientific-computer.authority="false"

ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OPL_NETWORK_ACCESS_DURING_RENDER=false \
    OPL_PACKAGE_INSTALL_DURING_RENDER_ALLOWED=false

# System runtime, prebuilt Debian Bookworm R core binaries, and publication CJK/Latin fonts.
RUN apt-get update && apt-get install -y --no-install-recommends \
      r-base-core \
      r-cran-jsonlite \
      r-cran-ggplot2 \
      r-cran-scales \
      r-cran-dplyr \
      r-cran-gridextra \
      r-cran-survival \
      r-cran-rcolorbrewer \
      r-cran-tidyr \
      r-cran-tibble \
      r-cran-stringr \
      r-cran-purrr \
      r-cran-forcats \
      r-cran-ggsci \
      libcairo2 \
      libfontconfig1 \
      libfreetype6 \
      libfribidi0 \
      libharfbuzz0b \
      libpng16-16 \
      libtiff6 \
      libxml2 \
      fontconfig \
      fonts-liberation \
      fonts-dejavu-core \
      fonts-noto-cjk \
      ca-certificates \
    && fc-cache -fv \
    && fc-list : family | grep -qi "Liberation" \
    && fc-list : family | grep -qi "DejaVu" \
    && fc-list :lang=zh-cn family | grep -qi "Noto.*CJK.*SC" \
    && rm -rf /var/lib/apt/lists/*

# Python scientific core (build-time install only; runtime forbids pip/uv installs).
RUN pip install --no-cache-dir \
      "numpy>=2.0,<3" \
      "pandas>=2.2,<3" \
      "scipy>=1.14,<2" \
      "pillow>=10.0,<14" \
      "pymupdf>=1.25,<2" \
      "defusedxml>=0.7,<1" \
      "lxml>=5.3,<7" \
      "jsonschema>=4.23,<5"

# Layer 1 R profile check (r_ggplot2_evidence_subprocess_v1 + survival/dplyr/scales/gridExtra).
RUN Rscript -e 'required <- c("jsonlite", "ggplot2", "ggsci", "grid", "scales", "dplyr", "gridExtra", "survival", "RColorBrewer", "tidyr", "tibble", "stringr", "purrr", "forcats"); \
    missing <- required[!vapply(required, requireNamespace, logical(1), quietly=TRUE)]; \
    if (length(missing)) stop(paste("Missing core R packages:", paste(missing, collapse=", "))); \
    for (p in c("jsonlite", "ggplot2", "ggsci", "grid", "survival")) library(p, character.only=TRUE)'

# Non-root user and immutable workspace mount points.
RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin oplsci \
    && mkdir -p /data/raw /work/derived /work/figures /work/scratch /opt/opl-sci \
    && chown -R oplsci:oplsci /work /opt/opl-sci

COPY packs/medical-display-core/src/fenggaolab_org_medical_display_core/geometry_audit.py /opt/opl-sci/geometry_audit.py
ENV PYTHONPATH=/opt/opl-sci \
    TMPDIR=/work/scratch \
    R_USER_CACHE_DIR=/work/scratch/r-cache \
    MPLCONFIGDIR=/work/scratch/matplotlib \
    XDG_CACHE_HOME=/work/scratch/cache

USER oplsci
WORKDIR /work
