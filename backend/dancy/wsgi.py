"""WSGI config for DancY."""
import os
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'dancy.settings')

from django.core.wsgi import get_wsgi_application
application = get_wsgi_application()
