# One image for TextileFlow, VisionQC, FactoryTrack and the relay: each Compose service runs a different command.
# Dependencies come from uv.lock (--frozen), the same versions the local path and the tests use.
# Not built on the development machine (no Docker there); see docs/validation/VALIDATION_REPORT.md.
FROM python:3.12-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /usr/local/bin/uv
# OpenCV (VisionQC) needs these shared libraries even without a display.
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv PATH=/opt/venv/bin:$PATH
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY packages packages
COPY apps/textileflow/backend apps/textileflow/backend
COPY apps/visionqc/backend apps/visionqc/backend
COPY apps/factorytrack/backend apps/factorytrack/backend
COPY scripts/relay.py scripts/relay.py
COPY infrastructure/docker/seed.py scripts/seed.py
RUN uv sync --frozen --no-dev --all-packages --all-extras
# The named volumes mount here; a path that exists in the image starts the volume with its owner, so the
# services (user app) can write uploads and images.
RUN useradd --create-home app && mkdir -p /data/uploads /data/images && chown -R app /data
USER app
