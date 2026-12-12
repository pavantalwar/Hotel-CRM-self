import logging
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

logger = logging.getLogger(__name__)


def broadcast_new_online_booking(booking, payment_method=None):
    """
    Broadcasts real-time notification to Hotel Admin and Staff dashboards
    when an online guest completes a booking.
    Triggers audio chime + live pulse toast:
    "🔔 New Online Booking! Siddharth V. booked Room 201 (₹7,000 paid via Razorpay)"
    """
    try:
        channel_layer = get_channel_layer()
        if not channel_layer:
            return

        hotel = getattr(booking, 'hotel', None)
        hotel_id = str(hotel.id) if hotel else ""
        hotel_name = hotel.name if hotel else "Hotel"

        # Resolve guest name
        guest_name = "Guest"
        if getattr(booking, 'guest', None) and getattr(booking.guest, 'name', None):
            guest_name = booking.guest.name
        elif getattr(booking, 'booked_by_user', None) and getattr(booking.booked_by_user, 'full_name', None):
            guest_name = booking.booked_by_user.full_name

        # Resolve room numbers
        rooms = list(booking.room.all())
        if rooms:
            room_names = ", ".join([f"Room {r.room_number}" for r in rooms])
        else:
            room_names = "Room"

        # Resolve payment method display
        if payment_method:
            pm_display = payment_method
        elif getattr(booking, 'payment_mode', None) == 'razorpay' or getattr(booking, 'payment_status', None) == 'paid':
            pm_display = "Razorpay"
        else:
            pm_display = "Pay at Hotel"

        # Formatted amount
        amount_num = int(float(booking.total_price or 0))
        amount_formatted = f"₹{amount_num:,}"

        # Exact requested toast format
        toast_message = f"🔔 New Online Booking! {guest_name} booked {room_names} ({amount_formatted} paid via {pm_display})"

        payload = {
            "type": "booking_notification_message",
            "data": {
                "id": str(booking.id),
                "custom_booking_code": booking.custom_booking_code,
                "hotel_id": hotel_id,
                "hotel_name": hotel_name,
                "guest_name": guest_name,
                "room_numbers": room_names,
                "room_ids": [str(r.id) for r in rooms],
                "total_price": float(booking.total_price or 0),
                "payment_mode": getattr(booking, 'payment_mode', 'online'),
                "payment_status": getattr(booking, 'payment_status', 'pending'),
                "payment_method": pm_display,
                "title": "🔔 New Online Booking!",
                "message": toast_message,
                "booking_type": getattr(booking, 'booking_type', 'ONLINE'),
                "created_at": booking.created_at.isoformat() if hasattr(booking, 'created_at') and booking.created_at else None,
            }
        }

        # Send to specific hotel admin/staff channel group
        if hotel_id:
            async_to_sync(channel_layer.group_send)(f"hotel_staff_admin_{hotel_id}", payload)
        # Also broadcast to global staff/admin group
        async_to_sync(channel_layer.group_send)("all_staff_admin", payload)
        logger.info(f"Broadcasted online booking chime: {toast_message}")

    except Exception as e:
        logger.warning(f"Failed to broadcast online booking chime: {e}")


def broadcast_room_availability_change(hotel_id, room_ids, room_numbers=None, event="room_booked", check_in=None, check_out=None):
    """
    Broadcasts live room availability updates to all browsing guests and staff.
    Prevents race conditions: if front-desk books Room 105 for a walk-in guest,
    any browsing guest immediately sees Room 105 become unavailable without refreshing.
    """
    try:
        channel_layer = get_channel_layer()
        if not channel_layer:
            return

        hotel_id_str = str(hotel_id)
        room_id_strs = [str(r) for r in room_ids] if room_ids else []
        room_num_list = [str(rn) for rn in room_numbers] if room_numbers else []

        payload = {
            "type": "room_availability_message",
            "data": {
                "hotel_id": hotel_id_str,
                "event": event,  # 'room_booked', 'room_freed', 'room_changed'
                "room_ids": room_id_strs,
                "room_numbers": room_num_list,
                "status": "unavailable" if event == "room_booked" else "available",
                "check_in": str(check_in) if check_in else None,
                "check_out": str(check_out) if check_out else None,
                "message": f"Rooms {', '.join(room_num_list)} availability updated."
            }
        }

        # Send to hotel availability group
        async_to_sync(channel_layer.group_send)(f"availability_hotel_{hotel_id_str}", payload)
        # Send to global availability group
        async_to_sync(channel_layer.group_send)("global_hotel_availability", payload)
        logger.info(f"Broadcasted live availability change for hotel {hotel_id_str}: {event} on {room_num_list}")

    except Exception as e:
        logger.warning(f"Failed to broadcast room availability: {e}")
