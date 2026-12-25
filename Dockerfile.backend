# =============================================================================
# Ghostfolio Agent - FastAPI Backend Dockerfile (Railway)
# =============================================================================
# Optimized for Railway deployment of the FastAPI backend only
#
# Build: docker build -f Dockerfile.backend -t ghostfolio-agent-backend .
# Run:   docker run -p 8000:8000 --env-file .env ghostfolio-agent-backend
# =============================================================================

# -----------------------------------------------------------------------------
# Builder stage
# -----------------------------------------------------------------------------
FROM python:3.12-slim AS builder

WORKDIR /app

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Create virtual environment
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# -----------------------------------------------------------------------------
# Production stage
# -----------------------------------------------------------------------------
FROM python:3.12-slim AS production

WORKDIR /app

# Install runtime dependencies (including git for repo cloning)
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    git \
    && rm -rf /var/lib/apt/lists/*

# Copy virtual environment from builder
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Set Python environment variables
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

# Create non-root user and data directory with proper permissions
RUN useradd --create-home --shell /bin/bash appuser && \
    mkdir -p /app/data && \
    chown -R appuser:appuser /app/data

# Set data directory environment variable
ENV DATA_DIR=/app/data

USER appuser

# Copy application code
COPY --chown=appuser:appuser src/ ./src/
COPY --chown=appuser:appuser evals/ ./evals/
COPY --chown=appuser:appuser pyproject.toml requirements.txt ./

# Railway provides PORT environment variable
ENV PORT=8000
EXPOSE 8000

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:${PORT:-8000}/health || exit 1

# Start command using Railway's PORT
CMD ["sh", "-c", "exec uvicorn src.api.routes:app --host 0.0.0.0 --port ${PORT:-8000}"]
