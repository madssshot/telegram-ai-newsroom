FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=UTC
WORKDIR /app

COPY pyproject.toml README.md ./
COPY newsroom ./newsroom
RUN pip install --no-cache-dir ".[mcp]"

RUN useradd --create-home newsroom && mkdir -p /app/data && chown newsroom /app/data
USER newsroom

VOLUME ["/app/data"]
CMD ["newsroom", "run", "--config", "/app/config.yaml"]
