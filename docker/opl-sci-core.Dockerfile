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
    TMPDIR=/work/scratch \
    R_USER_CACHE_DIR=/work/scratch/r-cache \
    MPLCONFIGDIR=/work/scratch/matplotlib \
    XDG_CACHE_HOME=/work/scratch/cache \
    OPL_NETWORK_ACCESS_DURING_RENDER=false \
    OPL_PACKAGE_INSTALL_DURING_RENDER_ALLOWED=false

# System toolchain, R core runtime, and publication CJK/Latin fonts.
RUN apt-get update && apt-get install -y --no-install-recommends \
      r-base-core \
      libcairo2 \
      libcurl4-openssl-dev \
      libfontconfig1 \
      libfreetype6 \
      libfribidi0 \
      libharfbuzz0b \
      libpng16-16 \
      libssl-dev \
      libtiff5 \
      libxml2-dev \
      fontconfig \
      fonts-liberation \
      fonts-dejavu-core \
      fonts-noto-cjk \
      ca-certificates \
    && fc-cache -fv \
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

# Layer 1 R profile: r_ggplot2_evidence_subprocess_v1 (jsonlite, ggplot2, ggsci, grid).
RUN Rscript -e 'install.packages(c("jsonlite", "ggplot2", "ggsci"), repos="https://cloud.r-project.org", Ncpus=parallel::detectCores()); \
    stopifnot(all(vapply(c("jsonlite", "ggplot2", "ggsci", "grid"), requireNamespace, logical(1), quietly=TRUE)))'

# Non-root user and immutable workspace mount points.
RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin oplsci \
    && mkdir -p /data/raw /work/derived /work/figures /work/scratch /opt/opl-sci \
    && chown -R oplsci:oplsci /work /opt/opl-sci

COPY packs/medical-display-core/src/fenggaolab_org_medical_display_core/geometry_audit.py /opt/opl-sci/geometry_audit.py
ENV PYTHONPATH=/opt/opl-sci

USER oplsci
WORKDIR /work
