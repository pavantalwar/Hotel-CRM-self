"""
ASGI config for hotelcrm project.

It exposes the ASGI callable as a module-level variable named ``application``.
Supports both standard HTTP traffic and real-time WebSockets via Django Channels.
"""

import os
from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "hotelcrm.settings")
django_asgi_app = get_asgi_application()

from channels.routing import ProtocolTypeRouter, URLRouter
from channels.auth import AuthMiddlewareStack
import hoteladmin.routing

application = ProtocolTypeRouter({
    "http": django_asgi_app,
    "websocket": AuthMiddlewareStack(
        URLRouter(
            hoteladmin.routing.websocket_urlpatterns
        )
    ),
})
