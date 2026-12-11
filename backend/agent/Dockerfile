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

# In the default operational mode nothing is written to disk: persistence lives in Operational.
USER kronflow

EXPOSE 8002

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=10 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/ready' % os.environ.get('PORT', '8002'), timeout=4).read()"]

# exec: uvicorn receives SIGTERM directly and drains requests within the grace period.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8002} --timeout-graceful-shutdown 30"]
