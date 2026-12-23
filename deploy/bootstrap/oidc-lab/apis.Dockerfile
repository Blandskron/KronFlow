# Disposable test image. run_apis.py sends only files that Git tracks or would track.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends postgresql redis-server && rm -rf /var/lib/apt/lists/*
WORKDIR /repo
COPY backend/auth/requirements.txt auth.txt
COPY backend/operational/requirements.txt operational.txt
COPY backend/agent/requirements.txt agent.txt
COPY backend/bff/requirements.txt bff.txt
RUN pip install --no-cache-dir -r auth.txt -r operational.txt -r agent.txt -r bff.txt
COPY . .
USER nobody
CMD ["python", "-B", "deploy/bootstrap/oidc-lab/apis_smoke.py"]
