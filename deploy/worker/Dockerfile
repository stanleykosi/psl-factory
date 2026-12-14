FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PSL_DJANGO_UI=0
WORKDIR /app
COPY requirements.lock requirements.deploy.txt ./
RUN pip install --no-cache-dir -r requirements.lock -r requirements.deploy.txt
COPY apps apps
COPY adapters adapters
COPY config config
COPY contracts contracts
COPY fixtures fixtures
COPY reference reference
COPY legacy_ui legacy_ui
COPY manage.py SOURCE-MANIFEST.json ./
COPY scripts/railway-worker.sh /app/railway-worker.sh
RUN mkdir -p /app/.runtime
# A worker never migrates, provisions users or serves web requests.
CMD ["sh", "-ec", "test \"$PSL_SERVICE_ROLE\" = worker && exec sh /app/railway-worker.sh"]
