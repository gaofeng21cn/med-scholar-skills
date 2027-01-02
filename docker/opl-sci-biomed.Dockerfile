# Layer 2: opl-sci-biomed (dual-arch linux/arm64 + linux/amd64)
# Extends opl-sci-core with all 10 specialist R profiles from
# packs/medical-display-core/renderer_dependency_profile.json.

ARG CORE_IMAGE=ghcr.io/gaofeng21cn/opl-sci-core:v1
FROM ${CORE_IMAGE}

LABEL org.opencontainers.image.title="opl-sci-biomed" \
      org.opencontainers.image.description="Layer 2 biomedical display and analysis image binding all 10 renderer_dependency_profile.json profiles" \
      org.opl.scientific-computer.schema="opl.scientific_computer.v1" \
      org.opl.scientific-computer.layer="biomed" \
      org.opl.scientific-computer.profiles="r_ggplot2_evidence_subprocess_v1,r_ggplot2_maftools_oncoplot_v1,r_ggplot2_ggradar_profile_v1,r_ggplot2_alluvial_transition_v1,r_ggplot2_ggconsort_reporting_flow_v1,r_ggplot2_survival_layout_v1,r_ggplot2_baseline_table_v1,r_ggplot2_heatmap_v1,r_ggplot2_tsne_v1,r_ggplot2_umap_v1" \
      org.opl.scientific-computer.network-access="false" \
      org.opl.scientific-computer.package-install-allowed="false" \
      org.opl.scientific-computer.authority="false"

USER root
ENV TMPDIR=/tmp

# Dev headers + Debian Bookworm prebuilt R/Bioconductor binaries for fast dual-arch builds.
RUN apt-get update && apt-get install -y --no-install-recommends \
      build-essential \
      gfortran \
      pkg-config \
      git \
      libblas-dev \
      liblapack-dev \
      zlib1g-dev \
      libbz2-dev \
      liblzma-dev \
      libpcre2-dev \
      libpng-dev \
      libjpeg-dev \
      libtiff-dev \
      libfreetype-dev \
      libfontconfig1-dev \
      libharfbuzz-dev \
      libfribidi-dev \
      libcairo2-dev \
      libcurl4-openssl-dev \
      libssl-dev \
      libxml2-dev \
      r-cran-biocmanager \
      r-cran-remotes \
      r-cran-data.table \
      r-cran-rtsne \
      r-cran-circlize \
      r-cran-patchwork \
      r-cran-ggalluvial \
      r-cran-uwot \
      r-cran-pheatmap \
      r-cran-svglite \
      r-cran-systemfonts \
      r-cran-ragg \
      r-bioc-complexheatmap \
      r-bioc-rhtslib \
      r-bioc-dnacopy \
    && rm -rf /var/lib/apt/lists/*

# Install remaining CRAN/Bioconductor packages and GitHub archive tarballs (no GitHub API calls).
RUN Rscript -e 'options(repos = c(CRAN = "https://cloud.r-project.org")); \
    ncpus <- max(1L, parallel::detectCores()); \
    need_bioc <- c("maftools", "ComplexHeatmap"); \
    need_bioc <- need_bioc[!vapply(need_bioc, requireNamespace, logical(1), quietly=TRUE)]; \
    if (length(need_bioc)) BiocManager::install(need_bioc, ask=FALSE, update=FALSE, Ncpus=ncpus); \
    need_cran <- c("uwot", "Rtsne", "circlize", "patchwork", "ggalluvial"); \
    need_cran <- need_cran[!vapply(need_cran, requireNamespace, logical(1), quietly=TRUE)]; \
    if (length(need_cran)) install.packages(need_cran, Ncpus=ncpus); \
    remotes::install_url("https://github.com/ricardo-bion/ggradar/archive/refs/heads/master.tar.gz", upgrade="never", dependencies=FALSE); \
    remotes::install_url("https://github.com/tgerke/ggconsort/archive/refs/heads/main.tar.gz", upgrade="never", dependencies=FALSE); \
    required <- c("jsonlite", "ggplot2", "ggsci", "grid", "dplyr", "survival", "maftools", "ggradar", "ggalluvial", "ggconsort", "patchwork", "gridExtra", "ComplexHeatmap", "circlize", "Rtsne", "uwot", "svglite"); \
    missing <- required[!vapply(required, requireNamespace, logical(1), quietly=TRUE)]; \
    if (length(missing)) stop(paste("Missing biomed R packages:", paste(missing, collapse=", "))); \
    for (p in required) library(p, character.only=TRUE); \
    stopifnot(packageVersion("ggconsort") >= "0.1.0"); \
    consort_exports <- c("cohort_start", "consort_box_add", "consort_arrow_add", "create_consort_data", "theme_consort"); \
    stopifnot(all(consort_exports %in% getNamespaceExports("ggconsort")))'

COPY packs/medical-display-core/rlib /opt/opl-sci/medical-display-core/rlib
COPY packs/medical-display-core/render.R /opt/opl-sci/medical-display-core/render.R
ENV OPL_MEDICAL_DISPLAY_CORE_ROOT=/opt/opl-sci/medical-display-core

RUN chown -R oplsci:oplsci /opt/opl-sci/medical-display-core

ENV TMPDIR=/work/scratch
USER oplsci
WORKDIR /work
