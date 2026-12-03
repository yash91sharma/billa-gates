# syntax disabled: syntax=docker/dockerfile:1.7
#
# Production image for billa-gates.
#
# Four stages; only artifacts from stages 1–3 land in the final image
# (no node, no pip, no build tools).
#
# Build:
#   docker build --build-arg RESTIC_ARCH=arm64 -t billa-gates .
#   docker build --build-arg RESTIC_ARCH=amd64 -t billa-gates .
#
# RESTIC_ARCH is required (no default) — build fails loudly without it.

# ─── Stage 1 — frontend-builder ───────────────────────────────────────────────
# Node 26 (LTS). Build-time only — no node reaches the runtime stage. Mirrored
# in .devcontainer/Dockerfile so the bundle is built on the major it is tested on.
FROM node:26-alpine AS frontend-builder
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci --prefer-offline
COPY frontend/ ./
RUN npm run build
# Output: /frontend/dist/

# ─── Stage 2 — restic-fetcher ─────────────────────────────────────────────────
FROM alpine:3.24 AS restic-fetcher
RUN apk add --no-cache curl bzip2
# 0.19.x is a floor, not just a bump: `--compression fastest|better` (offered
# by JobForm and stored by CompressionMode) does not exist before 0.19.0, and a
# job set to one would fail every run on an older binary.
ARG RESTIC_VERSION=0.19.1
ARG RESTIC_ARCH
# RESTIC_ARCH must be 'arm64' (Apple Silicon / ARM64 Linux) or 'amd64' (Intel/AMD).
# Fail the build immediately with a clear message if it's missing or wrong.
RUN if [ "$RESTIC_ARCH" != "arm64" ] && [ "$RESTIC_ARCH" != "amd64" ]; then \
      echo "ERROR: --build-arg RESTIC_ARCH must be 'arm64' or 'amd64' (got '${RESTIC_ARCH}')"; \
      exit 1; \
    fi
WORKDIR /tmp/restic
# Download into the original filename so SHA256SUMS lines match by name.
RUN ARCHIVE="restic_${RESTIC_VERSION}_linux_${RESTIC_ARCH}.bz2" \
    && BINARY="restic_${RESTIC_VERSION}_linux_${RESTIC_ARCH}" \
    && curl -fsSL "https://github.com/restic/restic/releases/download/v${RESTIC_VERSION}/${ARCHIVE}" -o "${ARCHIVE}" \
    && curl -fsSL "https://github.com/restic/restic/releases/download/v${RESTIC_VERSION}/SHA256SUMS" -o SHA256SUMS \
    && grep " ${ARCHIVE}\$" SHA256SUMS | sha256sum -c - \
    && bunzip2 "${ARCHIVE}" \
    && chmod 755 "${BINARY}" \
    && mv "${BINARY}" /restic
# Output: /restic

# ─── Stage 3 — python-builder ─────────────────────────────────────────────────
FROM python:3.15-alpine AS python-builder
RUN apk add --no-cache build-base
RUN python -m venv /venv
# Upgrade pip before installing anything, then strip pip from /venv once
# dependencies are installed so no vendored pip wheels ship to production.
RUN /venv/bin/pip install --no-cache-dir --upgrade "pip>=26.3"
COPY backend/requirements.txt /tmp/requirements.txt
RUN /venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt \
    && /venv/bin/pip uninstall --yes --quiet pip \
    && /venv/bin/python -m compileall -q /venv
# Output: /venv/

# ─── Stage 4 — runtime ────────────────────────────────────────────────────────
# Runs as root so restic can read arbitrary NAS UIDs under /sources/*:ro and
# preserve original ownership metadata in snapshots.
FROM python:3.15-alpine AS runtime
ARG VERSION=0.0.0
ARG REVISION=unknown
LABEL org.opencontainers.image.source="https://github.com/yash91sharma/billa-gates" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}"
# Pull latest Alpine security patches and strip system pip + ensurepip wheels
# (their vendored packages are a recurring CVE source and unneeded at runtime).
RUN apk update \
    && apk upgrade --no-cache \
    && apk add --no-cache ca-certificates \
    && python -m pip uninstall --yes --quiet pip \
    && rm -rf /usr/local/lib/python3.15/ensurepip

COPY --from=frontend-builder /frontend/dist  /app/static
COPY --from=restic-fetcher   /restic         /usr/local/bin/restic
COPY --from=python-builder   /venv           /venv
COPY backend/app             /app/app
COPY backend/alembic         /app/alembic
COPY backend/alembic.ini     /app/alembic.ini

# Pre-compile application bytecode so the container can run with read_only: true.
RUN /venv/bin/python -m compileall -q /app/app /app/alembic

ENV PATH="/venv/bin:$PATH"
ENV PYTHONPATH="/app"
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1
ENV RESTIC_CACHE_DIR="/app/data/restic-cache"

WORKDIR /app
EXPOSE 12345
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:12345/api/health', timeout=4)"]
ENTRYPOINT ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 12345 --no-server-header --no-proxy-headers --workers 1"]
