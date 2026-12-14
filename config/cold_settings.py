"""Independent control plane, never point at operational or recovered databases."""
import re

from apps.core.context import recovery_templates

from .settings import *

if not re.fullmatch(r'(?:test_)?psl_cold_[a-z0-9_]{1,40}', DATABASES['default']['NAME']):
    raise RuntimeError('Cold control plane requires a separately provisioned psl_cold_* database')
ROOT_URLCONF = 'config.cold_urls'
TEMPLATES = recovery_templates(BASE_DIR / 'config' / 'recovery' / 'templates')
LOGIN_URL = '/accounts/login/'
LOGOUT_REDIRECT_URL = LOGIN_URL
SESSION_COOKIE_NAME = 'psl_cold_session'
CSRF_COOKIE_NAME = 'psl_cold_csrf'
LOGIN_REDIRECT_URL = '/'
