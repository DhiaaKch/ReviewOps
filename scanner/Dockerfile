FROM aquasec/trivy:0.76.0 AS trivy

RUN trivy --quiet --timeout 15m --cache-dir /trivy-cache \
       --db-repository public.ecr.aws/aquasecurity/trivy-db:2 \
       --db-repository ghcr.io/aquasecurity/trivy-db:2 \
       image --download-db-only \
    && trivy --quiet --timeout 15m --cache-dir /trivy-cache \
       --java-db-repository public.ecr.aws/aquasecurity/trivy-java-db:1 \
       --java-db-repository ghcr.io/aquasecurity/trivy-java-db:1 \
       image --download-java-db-only

FROM python:3.12-slim

COPY --from=trivy /trivy-cache /opt/trivy-cache

ARG CODEQL_VERSION=2.27.2

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOME=/tmp \
    SEMGREP_SEND_METRICS=off \
    CODEQL_JAVA_ARGS=-Xmx1024m

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       ca-certificates \
       curl \
       libstdc++6 \
       unzip \
    && rm -rf /var/lib/apt/lists/*

RUN python -m pip install --no-cache-dir "setuptools<81" "semgrep==1.136.0"

RUN mkdir -p /opt/codeql \
    && curl --fail --location --silent --show-error \
       "https://github.com/github/codeql-cli-binaries/releases/download/v${CODEQL_VERSION}/codeql-linux64.zip" \
       --output /tmp/codeql-linux64.zip \
    && curl --fail --location --silent --show-error \
       "https://github.com/github/codeql-cli-binaries/releases/download/v${CODEQL_VERSION}/codeql-linux64.zip.checksum.txt" \
       --output /tmp/codeql.zip.checksum.txt \
    && cd /tmp \
    && sha256sum --check codeql.zip.checksum.txt \
    && unzip -q codeql-linux64.zip -d /opt \
    && rm codeql-linux64.zip codeql.zip.checksum.txt \
    && /opt/codeql/codeql pack download \
       --dir=/opt/codeql/qlpacks \
       codeql/python-queries@1.9.0 \
    && /opt/codeql/codeql version

COPY --from=trivy /usr/local/bin/trivy /usr/local/bin/trivy
COPY semgrep_rules.yml /opt/scanner/semgrep_rules.yml
COPY run_scanners.py /opt/scanner/run_scanners.py
COPY trivyignore /opt/scanner/trivyignore

RUN useradd --create-home --uid 10001 scanner \
    && mkdir -p /workspace/source /reports \
    && chown scanner:scanner /reports

WORKDIR /workspace
USER 10001:10001

ENTRYPOINT ["python", "/opt/scanner/run_scanners.py"]
