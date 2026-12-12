import json
import logging
from channels.generic.websocket import AsyncWebsocketConsumer

logger = logging.getLogger(__name__)


class HotelNotificationConsumer(AsyncWebsocketConsumer):
    """
    WebSocket consumer for Hotel Admin and Staff dashboards.
    Receives real-time chime alerts and pulse toast notifications
    when online guests complete bookings.
    """

    async def connect(self):
        self.hotel_id = self.scope.get('url_route', {}).get('kwargs', {}).get('hotel_id')
        self.groups_joined = set()

        # Always join global staff/admin group
        await self.channel_layer.group_add("all_staff_admin", self.channel_name)
        self.groups_joined.add("all_staff_admin")

        # Join specific hotel group if hotel_id is provided in URL
        if self.hotel_id:
            hotel_group = f"hotel_staff_admin_{self.hotel_id}"
            await self.channel_layer.group_add(hotel_group, self.channel_name)
            self.groups_joined.add(hotel_group)

        await self.accept()
        logger.info(f"Notification WS connected: {self.channel_name} (groups: {self.groups_joined})")

        # Send welcome ack
        await self.send(text_data=json.dumps({
            "type": "connection_established",
            "message": "Connected to real-time notification stream.",
            "hotel_id": str(self.hotel_id) if self.hotel_id else None
        }))

    async def disconnect(self, close_code):
        for group in self.groups_joined:
            await self.channel_layer.group_discard(group, self.channel_name)
        logger.info(f"Notification WS disconnected: {self.channel_name}")

    async def receive(self, text_data=None, bytes_data=None):
        if not text_data:
            return
        try:
            payload = json.loads(text_data)
            action = payload.get("action") or payload.get("type")

            if action == "ping":
                await self.send(text_data=json.dumps({"type": "pong"}))
            elif action == "subscribe_hotel":
                target_hotel = payload.get("hotel_id")
                if target_hotel:
                    hotel_group = f"hotel_staff_admin_{target_hotel}"
                    await self.channel_layer.group_add(hotel_group, self.channel_name)
                    self.groups_joined.add(hotel_group)
                    await self.send(text_data=json.dumps({
                        "type": "subscribed",
                        "hotel_id": str(target_hotel)
                    }))
        except Exception as e:
            logger.error(f"Error processing WS message: {e}")

    async def booking_notification_message(self, event):
        """
        Handler for booking_notification_message sent by channel layer group.
        """
        await self.send(text_data=json.dumps({
            "type": "booking_notification",
            "data": event.get("data", {})
        }))


class RoomAvailabilityConsumer(AsyncWebsocketConsumer):
    """
    WebSocket consumer for Live Room Availability synchronization.
    Broadcasts real-time updates when a room is booked, changed, or freed,
    preventing race conditions between walk-in and online guests.
    """

    async def connect(self):
        self.hotel_id = self.scope.get('url_route', {}).get('kwargs', {}).get('hotel_id')
        self.groups_joined = set()

        # Always join global availability group
        await self.channel_layer.group_add("global_hotel_availability", self.channel_name)
        self.groups_joined.add("global_hotel_availability")

        # Join specific hotel availability group if provided
        if self.hotel_id:
            hotel_group = f"availability_hotel_{self.hotel_id}"
            await self.channel_layer.group_add(hotel_group, self.channel_name)
            self.groups_joined.add(hotel_group)

        await self.accept()
        logger.info(f"Availability WS connected: {self.channel_name} (groups: {self.groups_joined})")

        await self.send(text_data=json.dumps({
            "type": "connection_established",
            "message": "Connected to live room availability stream.",
            "hotel_id": str(self.hotel_id) if self.hotel_id else None
        }))

    async def disconnect(self, close_code):
        for group in self.groups_joined:
            await self.channel_layer.group_discard(group, self.channel_name)
        logger.info(f"Availability WS disconnected: {self.channel_name}")

    async def receive(self, text_data=None, bytes_data=None):
        if not text_data:
            return
        try:
            payload = json.loads(text_data)
            action = payload.get("action") or payload.get("type")

            if action == "ping":
                await self.send(text_data=json.dumps({"type": "pong"}))
            elif action == "subscribe_hotel":
                target_hotel = payload.get("hotel_id")
                if target_hotel:
                    hotel_group = f"availability_hotel_{target_hotel}"
                    await self.channel_layer.group_add(hotel_group, self.channel_name)
                    self.groups_joined.add(hotel_group)
                    await self.send(text_data=json.dumps({
                        "type": "subscribed",
                        "hotel_id": str(target_hotel)
                    }))
        except Exception as e:
            logger.error(f"Error processing availability WS message: {e}")

    async def room_availability_message(self, event):
        """
        Handler for room_availability_message sent by channel layer group.
        """
        await self.send(text_data=json.dumps({
            "type": "room_availability_changed",
            "data": event.get("data", {})
        }))


class UnifiedHotelLiveConsumer(AsyncWebsocketConsumer):
    """
    Unified consumer supporting both live notifications and live room availability
    over a single WebSocket connection.
    """

    async def connect(self):
        self.hotel_id = self.scope.get('url_route', {}).get('kwargs', {}).get('hotel_id')
        self.groups_joined = set()

        # Join global notifications & availability
        for g in ["all_staff_admin", "global_hotel_availability"]:
            await self.channel_layer.group_add(g, self.channel_name)
            self.groups_joined.add(g)

        if self.hotel_id:
            for g in [f"hotel_staff_admin_{self.hotel_id}", f"availability_hotel_{self.hotel_id}"]:
                await self.channel_layer.group_add(g, self.channel_name)
                self.groups_joined.add(g)

        await self.accept()
        await self.send(text_data=json.dumps({
            "type": "connection_established",
            "message": "Connected to unified hotel live stream.",
            "hotel_id": str(self.hotel_id) if self.hotel_id else None
        }))

    async def disconnect(self, close_code):
        for group in self.groups_joined:
            await self.channel_layer.group_discard(group, self.channel_name)

    async def receive(self, text_data=None, bytes_data=None):
        if not text_data:
            return
        try:
            payload = json.loads(text_data)
            action = payload.get("action") or payload.get("type")
            if action == "ping":
                await self.send(text_data=json.dumps({"type": "pong"}))
            elif action == "subscribe_hotel":
                target_hotel = payload.get("hotel_id")
                if target_hotel:
                    for g in [f"hotel_staff_admin_{target_hotel}", f"availability_hotel_{target_hotel}"]:
                        await self.channel_layer.group_add(g, self.channel_name)
                        self.groups_joined.add(g)
                    await self.send(text_data=json.dumps({
                        "type": "subscribed",
                        "hotel_id": str(target_hotel)
                    }))
        except Exception as e:
            logger.error(f"Error in unified WS receive: {e}")

    async def booking_notification_message(self, event):
        await self.send(text_data=json.dumps({
            "type": "booking_notification",
            "data": event.get("data", {})
        }))

    async def room_availability_message(self, event):
        await self.send(text_data=json.dumps({
            "type": "room_availability_changed",
            "data": event.get("data", {})
        }))
