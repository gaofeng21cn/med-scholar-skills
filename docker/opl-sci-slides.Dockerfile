# Layer 3: opl-sci-slides (dual-arch linux/arm64 + linux/amd64)
# Extends opl-sci-core with typographic slide/book/report rendering tools.

ARG CORE_IMAGE=ghcr.io/gaofeng21cn/opl-sci-core:v1
FROM ${CORE_IMAGE}

LABEL org.opencontainers.image.title="opl-sci-slides" \
      org.opencontainers.image.description="Layer 3 slides, book, and editorial typesetting image for SlideForge, BookForge, and CapitalCompass" \
      org.opl.scientific-computer.schema="opl.scientific_computer.v1" \
      org.opl.scientific-computer.layer="slides" \
      org.opl.scientific-computer.profiles="opl-sci-slides" \
      org.opl.scientific-computer.network-access="false" \
      org.opl.scientific-computer.package-install-allowed="false" \
      org.opl.scientific-computer.authority="false"

USER root
ENV TMPDIR=/tmp

RUN apt-get update && apt-get install -y --no-install-recommends \
      chromium \
      fonts-noto-color-emoji \
      fonts-noto-core \
      poppler-utils \
      librsvg2-bin \
    && fc-cache -fv \
    && rm -rf /var/lib/apt/lists/*

ENV CHROME_BIN=/usr/bin/chromium \
    PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1

RUN pip install --no-cache-dir \
      "python-pptx>=1.0,<2" \
      "weasyprint>=63,<66"

# Build-time self-checks for headless typesetting toolchain.
RUN chromium --version \
    && weasyprint --version \
    && python3 -c "import pptx, weasyprint" \
    && pdftoppm -v 2>&1 | head -n 2 \
    && rsvg-convert --version

ENV TMPDIR=/work/scratch
USER oplsci
WORKDIR /work
