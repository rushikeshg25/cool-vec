# syntax=docker/dockerfile:1

# ============================================================
# Stage 1: Builder — install dependencies and compile C exts
# ============================================================
FROM python:3.12-slim AS builder

# Prevent .pyc files and enable unbuffered output
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Install build tools required for hnswlib (C++ extension)
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        gcc g++ cmake && \
    rm -rf /var/lib/apt/lists/*

# Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

# Copy dependency files first for layer caching
COPY pyproject.toml uv.lock ./

# Install production dependencies only (frozen lockfile)
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

# Copy application source code
COPY . .

# Install the project itself
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

# ============================================================
# Stage 2: Runtime — minimal image with only what's needed
# ============================================================
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    VEC_DB_PATH="/app/data"

# Install only runtime C library deps (libstdc++ for hnswlib)
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        libstdc++6 && \
    rm -rf /var/lib/apt/lists/*

# Create non-root user
RUN groupadd --gid 1000 app && \
    useradd --uid 1000 --gid app --shell /bin/bash --create-home app

WORKDIR /app

# Copy virtual environment and source from builder
COPY --from=builder --chown=app:app /app/.venv /app/.venv
COPY --from=builder --chown=app:app /app /app

# Create data directory for vector storage persistence
RUN mkdir -p /app/data && chown app:app /app/data

# Switch to non-root user
USER app

# Exercise the native extension in the final runtime without external services.
RUN DB_URI=sqlite:// python -c "from vec_db.storage import VecDB; import tempfile; d = tempfile.TemporaryDirectory(); db = VecDB(d.name, 2, 4); db.add([1, 0]); assert db.search([1, 0])[0]['id'] == 0; db.close()"

# Expose the FastAPI port
EXPOSE 8000

# Persist vector data across container restarts
VOLUME ["/app/data"]

# Health check
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/ready')" || exit 1

# Run the application
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
