FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    ATTACHMENT_STORAGE_DIR=/var/lib/kronflow/attachments

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && groupadd --system --gid 10001 kronflow \
    && useradd --system --uid 10001 --gid kronflow --no-create-home --home-dir /nonexistent kronflow \
    && mkdir -p /var/lib/kronflow/attachments \
    && chown -R kronflow:kronflow /var/lib/kronflow \
    && chmod 0700 /var/lib/kronflow/attachments

COPY app ./app
COPY scripts ./scripts

# Private attachments are the only files written. Mount one volume at ATTACHMENT_STORAGE_DIR
# in the API and the worker: retention and erasure sweeps run in the worker and must reach them.
USER kronflow

EXPOSE 8001

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=10 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/readyz' % os.environ.get('PORT', '8001'), timeout=4).read()"]

# exec: uvicorn receives SIGTERM directly and drains requests within the grace period.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8001} --timeout-graceful-shutdown 30"]
