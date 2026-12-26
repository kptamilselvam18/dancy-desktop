"""ASGI config for DancY."""
import os
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'dancy.settings')

from django.core.asgi import get_asgi_application
application = get_asgi_application()
