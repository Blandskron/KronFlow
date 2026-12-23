FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && groupadd --system --gid 10001 kronflow \
    && useradd --system --uid 10001 --gid kronflow --no-create-home --home-dir /nonexistent kronflow

COPY app ./app
USER kronflow

EXPOSE 8003

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=5 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/bff/health' % os.environ.get('PORT', '8003'), timeout=4).read()"]

# exec: uvicorn receives SIGTERM directly. No access log: callback addresses carry codes.
CMD ["sh", "-c", "exec uvicorn --factory app.main:create_app --host 0.0.0.0 --port ${PORT:-8003} --no-access-log --timeout-graceful-shutdown 30"]
