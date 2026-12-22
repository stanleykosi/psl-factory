FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PSL_DEPLOYED=1
RUN groupadd --gid 10001 psl && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin psl \
    && command -v timeout && command -v setpriv
WORKDIR /app
COPY requirements.lock requirements.deploy.txt ./
RUN pip install --no-cache-dir -r requirements.lock -r requirements.deploy.txt
COPY apps apps
COPY adapters adapters
COPY config config
COPY contracts contracts
COPY fixtures fixtures
COPY reference reference
COPY manage.py SOURCE-MANIFEST.json ./
COPY scripts/railway-worker.sh /app/railway-worker.sh
RUN install -d -o 10001 -g 10001 /app/.runtime
USER 10001:10001
# A worker never migrates, provisions users or serves web requests.
CMD ["sh", "-ec", "test \"$PSL_SERVICE_ROLE\" = worker && exec sh /app/railway-worker.sh"]
