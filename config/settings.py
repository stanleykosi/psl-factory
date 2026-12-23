import os
from ipaddress import ip_network
from pathlib import Path
from urllib.parse import urlsplit

from django.http.request import split_domain_port

from .build_identity import identity as source_identity


def _csv(name, default=''):
    return [item.strip() for item in os.getenv(name, default).split(',') if item.strip()]


def _environment():
    mode = os.getenv('PSL_ENV')
    deployed = (any(key.startswith('RAILWAY_') for key in os.environ)
                or any(key in os.environ for key in ('PSL_DEPLOYED', 'PSL_SERVICE_ROLE', 'K_SERVICE', 'DYNO')))
    if deployed and mode != 'production':
        raise RuntimeError('Set PSL_ENV=production for deployed services.')
    if mode is None:
        local = {'localhost', '127.0.0.1', '::1', '[::1]', 'testserver'}
        db_host = os.getenv('PGHOST', '')
        if (os.getenv('DJANGO_DEBUG', '').lower() in {'0', 'false'}
                or any(key in os.environ for key in ('PORT', 'GUNICORN_CMD_ARGS', 'DATABASE_URL', 'PSL_UPLOAD_BUCKET'))
                or (db_host and not db_host.startswith('/') and db_host not in local)
                or any(host not in local for host in _csv('PSL_ALLOWED_HOSTS'))
                or any(urlsplit(origin).hostname not in local for origin in _csv('PSL_FRONTEND_ORIGINS'))):
            raise RuntimeError('Set PSL_ENV explicitly for non-local settings.')
        return 'development'
    if mode not in ('development', 'production'):
        raise RuntimeError('PSL_ENV must be development or production.')
    return mode


BASE_DIR = Path(__file__).resolve().parent.parent
PSL_ENV = ENVIRONMENT = _environment()
PSL_PUBLIC_OPENAPI = os.getenv('PSL_PUBLIC_OPENAPI', '0') == '1'


def _trusted_proxies():
    raw = os.getenv('PSL_TRUSTED_PROXIES', '')
    if not raw:
        return ()
    try:
        networks = tuple(ip_network(item.strip(), strict=True) for item in raw.split(','))
    except ValueError as exc:
        raise RuntimeError('Set PSL_TRUSTED_PROXIES to exact ingress IP addresses or canonical CIDRs.') from exc
    if any(network.prefixlen == 0 for network in networks):
        raise RuntimeError('PSL_TRUSTED_PROXIES cannot trust all addresses.')
    return networks


PSL_TRUSTED_PROXIES = _trusted_proxies()
DEBUG = ENVIRONMENT == 'development'
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'filters': {'request': {'()': 'config.observability.RequestFilter'}},
    'formatters': {'safe': {'()': 'config.observability.SafeFormatter'}},
    'handlers': {'console': {'class': 'logging.StreamHandler', 'filters': ['request'], 'formatter': 'safe'}},
    'loggers': {
        'psl.access': {'handlers': ['console'], 'level': 'WARNING' if DEBUG else 'INFO', 'propagate': False},
        'django.server': {'handlers': ['console'], 'level': 'WARNING', 'propagate': False},
        'django.request': {'handlers': ['console'], 'level': 'ERROR', 'propagate': False},
        'django.security': {'handlers': ['console'], 'level': 'WARNING', 'propagate': False},
        'apps': {'handlers': ['console'], 'level': 'WARNING', 'propagate': False},
    },
}
SECRET_KEY = os.getenv('PSL_SECRET_KEY', 'local-development-only-do-not-deploy' if DEBUG else '')
if not DEBUG and (len(SECRET_KEY.strip()) < 50 or len(set(SECRET_KEY)) < 5
                  or SECRET_KEY.startswith(('django-insecure-', 'local-development-only'))):
    raise RuntimeError('Set a strong PSL_SECRET_KEY of at least 50 characters in production.')
PROCESS_BUILD_IDENTITY = source_identity(BASE_DIR)
DEPLOYMENT_REVISION = os.getenv('RAILWAY_GIT_COMMIT_SHA') or PROCESS_BUILD_IDENTITY
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 12}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]
ALLOWED_HOSTS = _csv('PSL_ALLOWED_HOSTS', 'localhost,127.0.0.1,testserver' if DEBUG else '')
RAILWAY_DOMAIN = os.getenv('RAILWAY_PUBLIC_DOMAIN')
if RAILWAY_DOMAIN:
    ALLOWED_HOSTS.extend([RAILWAY_DOMAIN, 'healthcheck.railway.app'])
if not DEBUG:
    if (not ALLOWED_HOSTS and os.getenv('PSL_SERVICE_ROLE') != 'worker') or any(
            host.startswith('.') or split_domain_port(host) != (host.lower().rstrip('.'), '')
            for host in ALLOWED_HOSTS):
        raise RuntimeError('Set PSL_ALLOWED_HOSTS to exact API hosts in production.')
    if PSL_TRUSTED_PROXIES:
        SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    SECURE_SSL_REDIRECT = True
    SECURE_REDIRECT_EXEMPT = [r'^health/$']
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True
INSTALLED_APPS = ['django.contrib.auth', 'django.contrib.contenttypes', 'django.contrib.sessions',
                  'django.contrib.messages'] + [
    f'apps.{name}' for name in ['core', 'identity', 'policy', 'workflows', 'pmo', 'finance', 'baas', 'documents', 'agents']]
MIDDLEWARE = ['apps.core.ingress.TrustedIngressMiddleware', 'config.observability.RequestIDMiddleware',
              'django.middleware.security.SecurityMiddleware', 'django.contrib.sessions.middleware.SessionMiddleware',
              'django.middleware.common.CommonMiddleware', 'django.middleware.csrf.CsrfViewMiddleware',
              'django.contrib.auth.middleware.AuthenticationMiddleware', 'apps.identity.staff_sessions.StaffSessionMiddleware',
              'django.contrib.messages.middleware.MessageMiddleware',
              'django.middleware.clickjacking.XFrameOptionsMiddleware']
ROOT_URLCONF = 'config.urls'
# Django's form widgets may use their packaged templates. All product screens are served by Next.js.
TEMPLATES = [{'BACKEND': 'django.template.backends.django.DjangoTemplates', 'DIRS': [], 'APP_DIRS': True}]
DATABASES = {'default': {'ENGINE': 'django.db.backends.postgresql', 'NAME': os.getenv('PGDATABASE') or os.getenv('POSTGRES_DB') or 'psl',
    'USER': os.getenv('PGUSER', 'psl'), 'PASSWORD': os.getenv('PGPASSWORD', ''),
    'HOST': os.getenv('PGHOST', '127.0.0.1'), 'PORT': os.getenv('PGPORT', '55432'),
    'CONN_MAX_AGE': int(os.getenv('PSL_DB_CONN_MAX_AGE', '0' if DEBUG else '60')), 'CONN_HEALTH_CHECKS': not DEBUG}}
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
USE_TZ = True
TIME_ZONE = 'Africa/Lagos'
LOGIN_URL = '/sign-in'
from .contact_runtime import load as load_contact_runtime
CONTACT_DELIVERY = load_contact_runtime()
# 14 Dec 2026: sending issued invoices to clients by email (adapters/invoice_email.py). Unset until the deployment has a
# mail provider; then Finance downloads the PDF and records how it was sent.
INVOICE_EMAIL_FROM = os.getenv('PSL_INVOICE_EMAIL_FROM', '')
EMAIL_HOST = os.getenv('PSL_EMAIL_HOST', '')
EMAIL_PORT = int(os.getenv('PSL_EMAIL_PORT', '587'))
EMAIL_HOST_USER = os.getenv('PSL_EMAIL_USER', '')
EMAIL_HOST_PASSWORD = os.getenv('PSL_EMAIL_PASSWORD', '')
EMAIL_USE_TLS = True
EMAIL_TIMEOUT = 20
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
# A separately hosted frontend can forward same-origin browser requests to Django.
# Trust only deployment-selected frontend origins. Django still requires the session CSRF token.
CSRF_TRUSTED_ORIGINS = _csv('PSL_FRONTEND_ORIGINS')
if any('*' in origin for origin in CSRF_TRUSTED_ORIGINS):
    raise ValueError('Set PSL_FRONTEND_ORIGINS to exact frontend origins.')
if not DEBUG:
    for origin in CSRF_TRUSTED_ORIGINS:
        parsed = urlsplit(origin)
        if (parsed.scheme != 'https' or origin != 'https://' + parsed.netloc
                or not split_domain_port(parsed.netloc)[0] or parsed.hostname.startswith('.')
                or parsed.port == 0):
            raise ValueError('Set PSL_FRONTEND_ORIGINS to exact HTTPS origins.')
CSRF_FAILURE_VIEW = 'apps.core.error_views.csrf_failure'
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'

# A separate pre-provisioned database; never the operational/test source database.
OPERATOR_DRILL_DATABASE = os.getenv('PSL_OPERATOR_DRILL_DB') or None

# Code/deployment-owned endpoint and secret-reference registries; never supplied URLs/credentials.
READINESS_ENDPOINTS = {}
READINESS_SECRET_REFS = {}
READINESS_DATABASE_REVISION = os.getenv('PSL_READINESS_DATABASE_REVISION') or None
from .pilot_runtime import load as load_pilot_runtime
PILOT_RUNTIME_IDENTITIES = load_pilot_runtime()

# Quarantine has no application/worker activation bypass. Offline verification only.
import re
if re.match(r'^(?:test_)?psl_recovery_', DATABASES['default']['NAME']):
    raise RuntimeError('Quarantined recovery database: authentication, application startup and outbound workers are prohibited; use offline verification')
from .recovery_runtime import load as load_recovery_runtime
APPLICATION_RECOVERY = load_recovery_runtime()
from .cold_runtime import load as load_cold_runtime
COLD_RECOVERY = load_cold_runtime()
from .reconstitution_runtime import load as load_reconstitution_runtime
RECONSTITUTION = load_reconstitution_runtime()
from .native_finance_runtime import load as load_native_finance_runtime
NATIVE_FINANCE = load_native_finance_runtime()
DATABASE_ROUTERS = ['adapters.finance_readback_database.Router']
FINANCE_INBOX_SENDERS = {}  # Deployment-owned sender/key/destination/case registry; no policy secrets.
from .integration_runtime import load as load_integration_runtime
_integration_runtime=load_integration_runtime()
READINESS_ENDPOINTS=_integration_runtime['endpoints']
READINESS_SECRET_REFS=_integration_runtime['secrets']
FINANCE_INBOX_SENDERS=_integration_runtime['finance_senders']

QUICKBOOKS_READS = _integration_runtime.get('quickbooks_reads', {})
