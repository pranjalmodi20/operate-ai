# syntax=docker/dockerfile:1
FROM python:3.13-slim-bookworm AS dependencies
WORKDIR /app
COPY requirements.txt requirements-ml.txt ./
RUN python -m venv /opt/venv \
    && /opt/venv/bin/python -m pip install --no-cache-dir 'pip==26.2' \
    && /opt/venv/bin/python -m pip install --no-cache-dir --only-binary=:all: \
       -r requirements.txt -r requirements-ml.txt \
    && /opt/venv/bin/python -m pip check

FROM python:3.13-slim-bookworm AS runtime
WORKDIR /app
ENV PATH="/opt/venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    APP_ENV=production LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false
RUN groupadd --gid 10001 operate && useradd --no-create-home --uid 10001 --gid operate operate
COPY --from=dependencies /opt/venv /opt/venv
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini container-start ./
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=8s --start-period=15s CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/api/v1/health/ready', timeout=6).close()"]
ENTRYPOINT ["/bin/sh", "/app/container-start"]
CMD ["api"]
