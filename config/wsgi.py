import os

from django.conf import settings
from django.core.wsgi import get_wsgi_application
from django.urls import resolve

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
if not os.getenv('PSL_ENV'):
    raise RuntimeError('Set PSL_ENV explicitly before starting WSGI.')
application = get_wsgi_application()

# Railway probes one worker. Load the API routes in each before serving a first staff request.
# Resolving the path never calls the health view or reads a staff record.
if settings.ROOT_URLCONF == 'config.urls':
    resolve('/health/')
