"""
WSGI config for webclient project.

It exposes the WSGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/3.1/howto/deployment/wsgi/
"""

import os

from core.translation import connect_uwsgi_catalog_reload
from django.core.wsgi import get_wsgi_application

if os.getenv("DJANGO_SETTINGS_MODULE") is None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "webclient.settings")

application = get_wsgi_application()
connect_uwsgi_catalog_reload()
