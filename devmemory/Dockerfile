FROM python:3.13-slim
ARG BUILD_ARCH
ARG BUILD_VERSION=0.5.0
LABEL io.hass.name="DevMemory" io.hass.description="Local-first development memory" io.hass.type="app" io.hass.version="$BUILD_VERSION" io.hass.arch="$BUILD_ARCH"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DEVMEMORY_DATA=/data DEVMEMORY_HOST=0.0.0.0 DEVMEMORY_MODE=ingress
WORKDIR /app
# Separate ARM64 inference environment, unused when semantic search is disabled.
COPY requirements-embeddings.txt ./
RUN if [ "$BUILD_ARCH" = aarch64 ]; then python -m venv /opt/devmemory-embeddings && /opt/devmemory-embeddings/bin/python -m pip install --no-cache-dir --only-binary=:all: -r requirements-embeddings.txt; fi
COPY server.py hybrid_search.py vector_index.py local_minilm.py semantic_search.py semantic_cli.py semantic_service.py semantic_worker.py semantic_managed.py github_sync.py github_scheduler.py mcp_server.py mcp_http.py mcp_managed.py connect-codex.ps1 index.html app.js style.css ./
EXPOSE 8099
CMD ["python", "server.py"]
