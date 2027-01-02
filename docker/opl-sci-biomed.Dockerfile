# Layer 2: opl-sci-biomed (dual-arch linux/arm64 + linux/amd64)
# Extends opl-sci-core with all 10 specialist R profiles from
# packs/medical-display-core/renderer_dependency_profile.json.

ARG CORE_IMAGE=opl-sci-core:latest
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

RUN apt-get update && apt-get install -y --no-install-recommends \
      build-essential \
      gfortran \
      libblas-dev \
      liblapack-dev \
      zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*

# Pre-install CRAN, Bioconductor, and GitHub-sourced display packages at build time.
RUN Rscript -e 'install.packages(c("BiocManager", "remotes", "dplyr", "ggalluvial", "patchwork", "gridExtra", "circlize", "Rtsne", "uwot"), repos="https://cloud.r-project.org", Ncpus=parallel::detectCores()); \
    BiocManager::install(c("maftools", "ComplexHeatmap"), ask=FALSE, update=FALSE); \
    remotes::install_github("ricardo-bion/ggradar", upgrade="never"); \
    remotes::install_github("tgerke/ggconsort", upgrade="never"); \
    required <- c("jsonlite", "ggplot2", "ggsci", "grid", "dplyr", "maftools", "ggradar", "ggalluvial", "ggconsort", "patchwork", "gridExtra", "ComplexHeatmap", "circlize", "Rtsne", "uwot"); \
    stopifnot(all(vapply(required, requireNamespace, logical(1), quietly=TRUE))); \
    stopifnot(packageVersion("ggconsort") >= "0.1.0"); \
    consort_exports <- c("cohort_start", "consort_box_add", "consort_arrow_add", "create_consort_data", "theme_consort"); \
    stopifnot(all(consort_exports %in% getNamespaceExports("ggconsort")))'

USER oplsci
WORKDIR /work
