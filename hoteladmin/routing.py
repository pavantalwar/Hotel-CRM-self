from django.urls import path, re_path
from . import consumers

websocket_urlpatterns = [
    # Hotel Admin & Staff live booking notifications & chimes
    re_path(r"^ws/hotel-notifications/(?:(?P<hotel_id>[0-9a-fA-F-]+)/)?$", consumers.HotelNotificationConsumer.as_asgi()),
    path("ws/hotel-notifications/", consumers.HotelNotificationConsumer.as_asgi()),

    # Real-time room availability sync for browsing guests and staff
    re_path(r"^ws/hotel-availability/(?:(?P<hotel_id>[0-9a-fA-F-]+)/)?$", consumers.RoomAvailabilityConsumer.as_asgi()),
    path("ws/hotel-availability/", consumers.RoomAvailabilityConsumer.as_asgi()),

    # Unified live socket
    re_path(r"^ws/live/(?:(?P<hotel_id>[0-9a-fA-F-]+)/)?$", consumers.UnifiedHotelLiveConsumer.as_asgi()),
    path("ws/live/", consumers.UnifiedHotelLiveConsumer.as_asgi()),
]
