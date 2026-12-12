from datetime import datetime, date, time
import random
import uuid
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Min, Count
from django.core.cache import cache
from django.conf import settings
from django.contrib.auth import authenticate
from django.utils import timezone

from rest_framework.views import APIView
from rest_framework import status
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework_simplejwt.authentication import JWTAuthentication

from core.utils import error_response, success_response, Response
from core.exception import SerializerError
from core import general
from core.razorpay_client import RazorpayService

from authentication.models import User, RoleChoices, GenderChoices
from superadmin.models import Hotel, Floor, Room, RoomStatusChoices
from .models import (
    Guest,
    GuestMember,
    Booking,
    BookingTypeChoices,
    BookingStatusChoices,
    BookingPayment,
    IDProofTypeChoices
)
from . import guest_validators
from .broadcaster import broadcast_new_online_booking, broadcast_room_availability_change


class GuestRegisterView(APIView):
    """
    POST /guest/register/
    Register a new guest user.
    """
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        try:
            validator = guest_validators.GuestRegisterValidator(data=request.data)
            if not validator.is_valid():
                raise SerializerError(validator.errors)

            data = validator.validated_data
            email = data.get("email").strip().lower()
            mobile = data.get("mobile").strip()
            password = data.get("password")
            full_name = data.get("full_name").strip()
            gender = data.get("gender", "male")

            # Check duplicate email
            if User.objects.filter(email=email).exists():
                return Response(
                    error_response(message="Email already registered", errors="An account with this email already exists."),
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Check duplicate mobile
            if mobile and User.objects.filter(mobile=mobile).exists():
                return Response(
                    error_response(message="Mobile already registered", errors="An account with this phone number already exists."),
                    status=status.HTTP_400_BAD_REQUEST
                )

            user = User.objects.create_user(
                email=email,
                password=password,
                full_name=full_name,
                mobile=mobile,
                role=RoleChoices.GUEST,
                gender=gender,
                is_active=True
            )

            tokens = general.get_tokens_for_user(user)

            return Response(
                success_response(
                    message="Guest registration successful.",
                    data={
                        "user": {
                            "id": str(user.id),
                            "full_name": user.full_name,
                            "email": user.email,
                            "mobile": user.mobile,
                            "role": user.role,
                            "gender": user.gender,
                        },
                        "tokens": tokens
                    }
                ),
                status=status.HTTP_201_CREATED
            )

        except SerializerError as e:
            return Response(
                error_response(message="Validation failed", errors=str(e)),
                status=status.HTTP_400_BAD_REQUEST
            )
        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class GuestSendOtpView(APIView):
    """
    POST /guest/send-otp/
    Send 6-digit login OTP to guest email or mobile.
    """
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        try:
            validator = guest_validators.GuestSendOtpValidator(data=request.data)
            if not validator.is_valid():
                raise SerializerError(validator.errors)

            query = validator.validated_data.get("email_or_phone").strip().lower()

            try:
                user = User.objects.filter(
                    Q(email=query) | Q(mobile=query),
                    role=RoleChoices.GUEST,
                    is_active=True
                ).first()
            except Exception:
                user = None

            if not user:
                return Response(
                    error_response(message="User not found", errors="No registered guest found with this email or mobile number."),
                    status=status.HTTP_404_NOT_FOUND
                )

            otp = str(random.randint(100000, 999999))
            cache_key = f"guest_otp_{user.id}"
            cache.set(cache_key, otp, timeout=300)

            return Response(
                success_response(
                    message="OTP sent successfully.",
                    data={
                        "email": user.email,
                        "mobile": user.mobile,
                        "otp": otp,  # provided in data for quick development/preview testing
                        "expires_in_seconds": 300
                    }
                ),
                status=status.HTTP_200_OK
            )

        except SerializerError as e:
            return Response(
                error_response(message="Validation failed", errors=str(e)),
                status=status.HTTP_400_BAD_REQUEST
            )
        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class GuestLoginView(APIView):
    """
    POST /guest/login/
    Login for guests using Password OR OTP.
    """
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        try:
            validator = guest_validators.GuestLoginValidator(data=request.data)
            if not validator.is_valid():
                raise SerializerError(validator.errors)

            data = validator.validated_data
            query = data.get("email_or_phone").strip().lower()
            password = data.get("password")
            otp = data.get("otp")

            user = User.objects.filter(
                Q(email=query) | Q(mobile=query),
                role=RoleChoices.GUEST,
                is_active=True
            ).first()

            if not user:
                return Response(
                    error_response(message="Guest not found", errors="No registered guest account found with these credentials."),
                    status=status.HTTP_404_NOT_FOUND
                )

            # Option A: Login via OTP
            if otp:
                cache_key = f"guest_otp_{user.id}"
                cached_otp = cache.get(cache_key)

                if not cached_otp:
                    return Response(
                        error_response(message="OTP expired or not found", errors="The OTP has expired or was not requested."),
                        status=status.HTTP_400_BAD_REQUEST
                    )

                if str(cached_otp) != str(otp):
                    return Response(
                        error_response(message="Invalid OTP", errors="The OTP entered is incorrect."),
                        status=status.HTTP_400_BAD_REQUEST
                    )

                cache.delete(cache_key)

            # Option B: Login via Password
            elif password:
                if not user.check_password(password):
                    return Response(
                        error_response(message="Invalid password", errors="Incorrect password provided."),
                        status=status.HTTP_401_UNAUTHORIZED
                    )
            else:
                return Response(
                    error_response(message="Authentication required", errors="Please provide either password or OTP to log in."),
                    status=status.HTTP_400_BAD_REQUEST
                )

            user.last_login = timezone.now()
            user.save(update_fields=['last_login'])

            tokens = general.get_tokens_for_user(user)

            return Response(
                success_response(
                    message="Login successful.",
                    data={
                        "user": {
                            "id": str(user.id),
                            "full_name": user.full_name,
                            "email": user.email,
                            "mobile": user.mobile,
                            "role": user.role,
                            "gender": user.gender,
                        },
                        "tokens": tokens
                    }
                ),
                status=status.HTTP_200_OK
            )

        except SerializerError as e:
            return Response(
                error_response(message="Validation failed", errors=str(e)),
                status=status.HTTP_400_BAD_REQUEST
            )
        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class GuestHotelsListView(APIView):
    """
    GET /guest/hotels/
    Public listing of active hotels with search and pricing preview.
    """
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        try:
            hotels_qs = Hotel.objects.filter(is_active=True).select_related('owner')

            search = request.query_params.get("search")
            if search:
                hotels_qs = hotels_qs.filter(
                    Q(name__icontains=search) |
                    Q(city__icontains=search) |
                    Q(address__icontains=search)
                )

            city = request.query_params.get("city")
            if city:
                hotels_qs = hotels_qs.filter(city__iexact=city)

            hotels_data = []
            for h in hotels_qs:
                rooms_qs = Room.objects.filter(floor__hotel=h, is_active=True)
                total_rooms = rooms_qs.count()
                vacant_rooms = rooms_qs.filter(status=RoomStatusChoices.VACANT).count()
                min_price = rooms_qs.aggregate(Min('price'))['price__min'] or 2500

                hotels_data.append({
                    "id": str(h.id),
                    "name": h.name,
                    "city": h.city or "Hyderabad",
                    "state": h.state or "Telangana",
                    "address": h.address or "",
                    "pincode": h.pincode or "",
                    "contact_phone": h.contact_phone or h.owner.mobile if h.owner else "",
                    "contact_email": h.contact_email or h.owner.email if h.owner else "",
                    "no_of_floors": h.no_of_floors,
                    "total_rooms": total_rooms,
                    "vacant_rooms": vacant_rooms,
                    "starting_price": float(min_price),
                    "rating": 4.8,
                    "amenities": ["High-Speed Wi-Fi", "Air Conditioning", "24/7 Front Desk", "Room Service", "Free Parking"]
                })

            cities = list(Hotel.objects.filter(is_active=True).values_list('city', flat=True).distinct())
            cities = [c for c in cities if c]

            return Response(
                success_response(
                    message="Hotels retrieved successfully.",
                    data={
                        "hotels": hotels_data,
                        "available_cities": cities
                    }
                ),
                status=status.HTTP_200_OK
            )
        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class GuestHotelDetailView(APIView):
    """
    GET /guest/hotels/<hotel_id>/
    Public detailed information for a single hotel.
    """
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request, hotel_id):
        try:
            try:
                hotel = Hotel.objects.select_related('owner').get(id=hotel_id, is_active=True)
            except Hotel.DoesNotExist:
                return Response(
                    error_response(message="Hotel not found", errors="The specified hotel does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            floors = Floor.objects.filter(hotel=hotel, is_active=True).order_by('floor_number')
            rooms = Room.objects.filter(floor__hotel=hotel, is_active=True).select_related('room_type', 'floor')
            min_price = rooms.aggregate(Min('price'))['price__min'] or 2500

            data = {
                "id": str(hotel.id),
                "name": hotel.name,
                "city": hotel.city,
                "state": hotel.state,
                "address": hotel.address,
                "pincode": hotel.pincode,
                "contact_phone": hotel.contact_phone or (hotel.owner.mobile if hotel.owner else ""),
                "contact_email": hotel.contact_email or (hotel.owner.email if hotel.owner else ""),
                "no_of_floors": hotel.no_of_floors,
                "total_rooms": rooms.count(),
                "vacant_rooms": rooms.filter(status=RoomStatusChoices.VACANT).count(),
                "starting_price": float(min_price),
                "rating": 4.9,
                "description": f"Welcome to {hotel.name}, offering premier hospitality, luxury suites, and prime location access in {hotel.city}.",
                "amenities": [
                    "Free High-Speed Wi-Fi",
                    "Climate-Controlled AC",
                    "24/7 Room Service & Dining",
                    "Complimentary Breakfast",
                    "Valet Parking",
                    "Smart Flat-screen TV",
                    "Modern En-suite Bathrooms"
                ],
                "floors": [
                    {
                        "id": str(f.id),
                        "floor_number": f.floor_number,
                        "rooms_count": rooms.filter(floor=f).count()
                    }
                    for f in floors
                ]
            }

            return Response(
                success_response(data=data, message="Hotel details fetched successfully."),
                status=status.HTTP_200_OK
            )
        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class GuestAvailableRoomsView(APIView):
    """
    GET /guest/rooms/available/
    Finds vacant rooms in a hotel for a given date range.
    Filters out rooms booked in overlapping active bookings or under maintenance.
    """
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        try:
            hotel_id = request.query_params.get("hotel_id")
            from_date_str = request.query_params.get("from_date")
            to_date_str = request.query_params.get("to_date")

            if not hotel_id:
                return Response(
                    error_response(message="Hotel ID required", errors="hotel_id is required."),
                    status=status.HTTP_400_BAD_REQUEST
                )

            try:
                hotel = Hotel.objects.get(id=hotel_id, is_active=True)
            except Hotel.DoesNotExist:
                return Response(
                    error_response(message="Hotel not found", errors="The specified hotel does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            # Default date range: today to tomorrow
            today = date.today()
            if from_date_str:
                from_date = datetime.strptime(from_date_str, "%Y-%m-%d").date()
            else:
                from_date = today

            if to_date_str:
                to_date = datetime.strptime(to_date_str, "%Y-%m-%d").date()
            else:
                to_date = from_date + timezone.timedelta(days=1)

            if from_date >= to_date:
                return Response(
                    error_response(message="Invalid dates", errors="to_date must be strictly after from_date."),
                    status=status.HTTP_400_BAD_REQUEST
                )

            # 1. Rooms booked in overlapping active bookings
            overlapping_booked_rooms = Booking.objects.filter(
                hotel=hotel,
                status__in=[BookingStatusChoices.PENDING, BookingStatusChoices.CHECKED_IN],
                check_in__lt=to_date,
                check_out__gt=from_date
            ).values_list('room__id', flat=True)

            booked_room_ids = set(filter(None, overlapping_booked_rooms))

            # 2. Query available rooms
            available_rooms = Room.objects.filter(
                floor__hotel=hotel,
                is_active=True
            ).exclude(
                status=RoomStatusChoices.MAINTENANCE
            ).exclude(
                id__in=booked_room_ids
            ).select_related('floor', 'room_type').order_by('floor__floor_number', 'room_number')

            rooms_data = [
                {
                    "id": str(r.id),
                    "room_number": r.room_number,
                    "floor_id": str(r.floor.id),
                    "floor_number": r.floor.floor_number,
                    "price": float(r.price),
                    "is_ac": r.is_ac,
                    "status": r.status,
                    "room_type": r.room_type.name if r.room_type else ("Deluxe AC" if r.is_ac else "Standard Non-AC")
                }
                for r in available_rooms
            ]

            nights = max(1, (to_date - from_date).days)

            return Response(
                success_response(
                    message="Available rooms fetched successfully.",
                    data={
                        "hotel_id": str(hotel.id),
                        "hotel_name": hotel.name,
                        "from_date": str(from_date),
                        "to_date": str(to_date),
                        "duration_in_days": nights,
                        "available_count": len(rooms_data),
                        "rooms": rooms_data
                    }
                ),
                status=status.HTTP_200_OK
            )
        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class GuestCreateBookingView(APIView):
    """
    POST /guest/bookings/create/
    Authenticated guest creates a room booking.
    Supports 'pay_at_hotel' (payment pending) and 'razorpay' (creates order).
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            user = request.user
            validator = guest_validators.GuestBookingCreateValidator(data=request.data)
            if not validator.is_valid():
                raise SerializerError(validator.errors)

            data = validator.validated_data
            hotel_id = data.get("hotel_id")
            room_ids = data.get("room_ids")
            check_in = data.get("check_in")
            check_out = data.get("check_out")
            check_in_time = data.get("check_in_time", time(12, 0))
            check_out_time = data.get("check_out_time", time(11, 0))
            no_of_guests = data.get("no_of_guests", 1)
            special_requests = data.get("special_requests", "")
            payment_mode = data.get("payment_mode", "pay_at_hotel")
            pay_full = data.get("pay_full", False)
            guest_members_data = data.get("guest_members", [])

            try:
                hotel = Hotel.objects.get(id=hotel_id, is_active=True)
            except Hotel.DoesNotExist:
                return Response(
                    error_response(message="Hotel not found", errors="The specified hotel does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            # Check room conflict
            overlapping_conflict = Booking.objects.filter(
                hotel=hotel,
                room__id__in=room_ids,
                status__in=[BookingStatusChoices.PENDING, BookingStatusChoices.CHECKED_IN],
                check_in__lt=check_out,
                check_out__gt=check_in
            ).exists()

            if overlapping_conflict:
                return Response(
                    error_response(
                        message="Room unavailable",
                        errors="One or more selected rooms are already booked for the selected dates."
                    ),
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Query rooms
            rooms = list(Room.objects.filter(id__in=room_ids, floor__hotel=hotel, is_active=True))
            if len(rooms) != len(room_ids):
                return Response(
                    error_response(message="Invalid rooms", errors="One or more selected rooms do not belong to this hotel."),
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Duration and Pricing
            nights = max(1, (check_out - check_in).days)
            rooms_total_per_night = sum(Decimal(str(r.price)) for r in rooms)
            total_price = rooms_total_per_night * nights

            with transaction.atomic():
                # 1. Resolve or create Guest record for this hotel
                guest, _ = Guest.objects.get_or_create(
                    hotel=hotel,
                    phone=user.mobile or "9999999999",
                    defaults={
                        "name": user.full_name,
                        "email": user.email,
                        "gender": user.gender,
                        "id_proof_type": IDProofTypeChoices.AADHAR,
                        "id_proof_number": "Provided Online",
                    }
                )

                # 2. Generate unique booking code
                hotel_prefix = "".join(filter(str.isalnum, hotel.name))[:3].upper() or "HTL"
                random_code = str(random.randint(10000, 99999))
                custom_booking_code = f"BK-{hotel_prefix}-{random_code}"

                # 3. Create Booking
                booking = Booking.objects.create(
                    guest=guest,
                    hotel=hotel,
                    booked_by_user=user,
                    check_in=check_in,
                    check_out=check_out,
                    check_in_time=check_in_time,
                    check_out_time=check_out_time,
                    status=BookingStatusChoices.PENDING,
                    booking_type=BookingTypeChoices.ONLINE,
                    total_price=total_price,
                    advance_amount=Decimal('0.00'),
                    duration_in_days=nights,
                    no_of_guests=no_of_guests,
                    special_requests=special_requests,
                    custom_booking_code=custom_booking_code,
                    payment_mode=payment_mode,
                    payment_status='pending'
                )
                booking.room.set(rooms)

                # 4. Create Guest Members if provided
                for m_data in guest_members_data:
                    m_phone = m_data.get("phone") or f"{user.mobile}_{random.randint(100, 999)}"
                    member, _ = GuestMember.objects.get_or_create(
                        hotel=hotel,
                        phone=m_phone,
                        defaults={
                            "guest": guest,
                            "name": m_data.get("name"),
                            "age": m_data.get("age", 25),
                            "gender": m_data.get("gender", "male"),
                            "id_proof_type": m_data.get("id_proof_type", IDProofTypeChoices.AADHAR),
                            "id_proof_number": m_data.get("id_proof_number", ""),
                        }
                    )
                    booking.guest_members.add(member)

            # 5. Handle Payment Flow
            razorpay_order = None
            if payment_mode == 'razorpay':
                # Online payment amount
                pay_amount = total_price if pay_full else (total_price * Decimal('0.20'))  # 20% advance or full
                pay_amount_int = int(pay_amount)
                amount_in_paise = max(100, pay_amount_int * 100)  # min ₹1.00 in paise

                try:
                    order_receipt = f"rcpt_{booking.custom_booking_code}"
                    razorpay_order = RazorpayService.create_order(
                        amount_in_paise=amount_in_paise,
                        receipt=order_receipt,
                        notes={
                            "booking_code": booking.custom_booking_code,
                            "guest_name": user.full_name,
                            "guest_email": user.email or "",
                            "hotel_name": hotel.name
                        }
                    )
                    booking.razorpay_order_id = razorpay_order.get("id")
                    booking.save(update_fields=['razorpay_order_id'])
                except Exception as rz_err:
                    # Fallback to pay_at_hotel if Razorpay order creation fails
                    booking.payment_mode = 'pay_at_hotel'
                    booking.save(update_fields=['payment_mode'])
                    razorpay_order = None

            # Real-Time WebSockets: Live Availability Sync to prevent race conditions
            broadcast_room_availability_change(
                hotel_id=hotel.id,
                room_ids=[r.id for r in rooms],
                room_numbers=[r.room_number for r in rooms],
                event="room_booked",
                check_in=check_in,
                check_out=check_out
            )

            # If booking is confirmed with pay_at_hotel, trigger instant audio chime + toast for Admin & Staff
            if payment_mode == 'pay_at_hotel':
                broadcast_new_online_booking(booking, payment_method="Pay at Hotel")

            return Response(
                success_response(
                    message="Booking initiated successfully.",
                    data={
                        "booking": {
                            "id": str(booking.id),
                            "custom_booking_code": booking.custom_booking_code,
                            "hotel_id": str(hotel.id),
                            "hotel_name": hotel.name,
                            "hotel_city": hotel.city,
                            "hotel_address": hotel.address,
                            "check_in": str(booking.check_in),
                            "check_out": str(booking.check_out),
                            "duration_in_days": booking.duration_in_days,
                            "rooms": [r.room_number for r in rooms],
                            "total_price": float(booking.total_price),
                            "advance_amount": float(booking.advance_amount),
                            "balance_amount": float(booking.balance_amount),
                            "payment_mode": booking.payment_mode,
                            "payment_status": booking.payment_status,
                            "status": booking.status,
                        },
                        "razorpay": {
                            "order_id": razorpay_order.get("id") if razorpay_order else None,
                            "amount": razorpay_order.get("amount") if razorpay_order else None,
                            "currency": "INR",
                            "key_id": settings.RAZORPAY_KEY_ID
                        } if razorpay_order else None
                    }
                ),
                status=status.HTTP_201_CREATED
            )

        except SerializerError as e:
            return Response(
                error_response(message="Validation failed", errors=str(e)),
                status=status.HTTP_400_BAD_REQUEST
            )
        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class GuestVerifyRazorpayPaymentView(APIView):
    """
    POST /guest/bookings/verify-payment/
    Verify Razorpay payment signature, mark booking as paid and record BookingPayment.
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            validator = guest_validators.GuestPaymentVerifyValidator(data=request.data)
            if not validator.is_valid():
                raise SerializerError(validator.errors)

            data = validator.validated_data
            booking_id = data.get("booking_id")
            order_id = data.get("razorpay_order_id")
            payment_id = data.get("razorpay_payment_id")
            signature = data.get("razorpay_signature")

            try:
                booking = Booking.objects.select_related('hotel').get(id=booking_id)
            except Booking.DoesNotExist:
                return Response(
                    error_response(message="Booking not found", errors="The specified booking does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            is_valid = RazorpayService.verify_signature(
                order_id=order_id,
                payment_id=payment_id,
                signature=signature
            )

            if not is_valid:
                return Response(
                    error_response(message="Payment verification failed", errors="Razorpay signature verification failed."),
                    status=status.HTTP_400_BAD_REQUEST
                )

            with transaction.atomic():
                # Advance amount paid or full
                paid_amount = booking.total_price  # or advance paid
                booking.payment_status = 'paid'
                booking.advance_amount = paid_amount
                booking.razorpay_payment_id = payment_id
                booking.razorpay_signature = signature
                booking.status = BookingStatusChoices.PENDING
                booking.save(update_fields=['payment_status', 'advance_amount', 'razorpay_payment_id', 'razorpay_signature', 'status'])

                # Record transaction
                BookingPayment.objects.create(
                    booking=booking,
                    user=request.user,
                    payment_method='razorpay',
                    amount=paid_amount,
                    payment_status='success',
                    razorpay_order_id=order_id,
                    razorpay_payment_id=payment_id,
                    razorpay_signature=signature
                )

            # Real-Time WebSockets: Instant Booking Chime for Admin & Staff upon Razorpay confirmation
            broadcast_new_online_booking(booking, payment_method="Razorpay")
            if booking.hotel:
                broadcast_room_availability_change(
                    hotel_id=booking.hotel.id,
                    room_ids=[r.id for r in booking.room.all()],
                    room_numbers=[r.room_number for r in booking.room.all()],
                    event="room_booked",
                    check_in=booking.check_in,
                    check_out=booking.check_out
                )

            return Response(
                success_response(
                    message="Payment verified successfully! Booking confirmed.",
                    data={
                        "booking_id": str(booking.id),
                        "custom_booking_code": booking.custom_booking_code,
                        "payment_status": booking.payment_status,
                        "advance_amount": float(booking.advance_amount),
                        "razorpay_payment_id": payment_id
                    }
                ),
                status=status.HTTP_200_OK
            )

        except SerializerError as e:
            return Response(
                error_response(message="Validation failed", errors=str(e)),
                status=status.HTTP_400_BAD_REQUEST
            )
        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class GuestBookingsHistoryView(APIView):
    """
    GET /guest/bookings/
    List of all bookings made by this logged in guest across hotels.
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            user = request.user
            bookings_qs = Booking.objects.filter(
                Q(booked_by_user=user) |
                Q(guest__email=user.email) |
                Q(guest__phone=user.mobile)
            ).select_related('hotel', 'guest').prefetch_related('room', 'room__floor', 'guest_members', 'payments').order_by('-created_at')

            status_filter = request.query_params.get("status")
            if status_filter:
                bookings_qs = bookings_qs.filter(status=status_filter)

            data = []
            for b in bookings_qs:
                rooms_list = [
                    {
                        "id": str(r.id),
                        "room_number": r.room_number,
                        "floor_number": r.floor.floor_number if r.floor else 1,
                        "price": float(r.price),
                        "is_ac": r.is_ac
                    }
                    for r in b.room.all()
                ]

                payments_list = [
                    {
                        "id": str(p.id),
                        "amount": float(p.amount),
                        "payment_method": p.payment_method,
                        "payment_status": p.payment_status,
                        "razorpay_payment_id": p.razorpay_payment_id,
                        "payment_date": p.payment_date.strftime("%Y-%m-%d %H:%M") if p.payment_date else None
                    }
                    for p in b.payments.all()
                ]

                data.append({
                    "id": str(b.id),
                    "custom_booking_code": b.custom_booking_code or str(b.id)[:8],
                    "hotel": {
                        "id": str(b.hotel.id) if b.hotel else None,
                        "name": b.hotel.name if b.hotel else "Unknown Hotel",
                        "city": b.hotel.city if b.hotel else "N/A",
                        "address": b.hotel.address if b.hotel else "",
                        "contact_phone": b.hotel.contact_phone if b.hotel else ""
                    },
                    "check_in": str(b.check_in),
                    "check_out": str(b.check_out),
                    "check_in_time": b.check_in_time.strftime("%H:%M") if b.check_in_time else "12:00",
                    "check_out_time": b.check_out_time.strftime("%H:%M") if b.check_out_time else "11:00",
                    "duration_in_days": b.duration_in_days,
                    "status": b.status,
                    "booking_type": b.booking_type,
                    "payment_mode": b.payment_mode,
                    "payment_status": b.payment_status,
                    "total_price": float(b.total_price),
                    "advance_amount": float(b.advance_amount),
                    "balance_amount": float(b.balance_amount),
                    "no_of_guests": b.no_of_guests,
                    "special_requests": b.special_requests,
                    "created_at": b.created_at.strftime("%Y-%m-%d %H:%M"),
                    "rooms": rooms_list,
                    "guest_members_count": b.guest_members.count(),
                    "payments": payments_list
                })

            return Response(
                success_response(data=data, message="Guest bookings history fetched successfully."),
                status=status.HTTP_200_OK
            )
        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class GuestBookingDetailView(APIView):
    """
    GET /guest/bookings/<booking_id>/
    Detail view of single booking for guest.
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request, booking_id):
        try:
            user = request.user
            try:
                b = Booking.objects.select_related('hotel', 'guest').prefetch_related(
                    'room', 'room__floor', 'guest_members', 'payments'
                ).get(
                    Q(id=booking_id) & (
                        Q(booked_by_user=user) | Q(guest__email=user.email) | Q(guest__phone=user.mobile)
                    )
                )
            except Booking.DoesNotExist:
                return Response(
                    error_response(message="Booking not found", errors="The specified booking does not exist or access is denied."),
                    status=status.HTTP_404_NOT_FOUND
                )

            data = {
                "id": str(b.id),
                "custom_booking_code": b.custom_booking_code,
                "hotel": {
                    "id": str(b.hotel.id) if b.hotel else None,
                    "name": b.hotel.name if b.hotel else "N/A",
                    "city": b.hotel.city if b.hotel else "N/A",
                    "address": b.hotel.address if b.hotel else "",
                    "contact_phone": b.hotel.contact_phone if b.hotel else "",
                    "contact_email": b.hotel.contact_email if b.hotel else "",
                },
                "check_in": str(b.check_in),
                "check_out": str(b.check_out),
                "duration_in_days": b.duration_in_days,
                "status": b.status,
                "payment_mode": b.payment_mode,
                "payment_status": b.payment_status,
                "total_price": float(b.total_price),
                "advance_amount": float(b.advance_amount),
                "balance_amount": float(b.balance_amount),
                "no_of_guests": b.no_of_guests,
                "special_requests": b.special_requests,
                "created_at": b.created_at.strftime("%Y-%m-%d %H:%M"),
                "rooms": [
                    {
                        "id": str(r.id),
                        "room_number": r.room_number,
                        "floor_number": r.floor.floor_number if r.floor else 1,
                        "price": float(r.price),
                        "is_ac": r.is_ac,
                    }
                    for r in b.room.all()
                ],
                "guest_members": [
                    {
                        "id": str(m.id),
                        "name": m.name,
                        "age": m.age,
                        "gender": m.gender,
                        "id_proof_type": m.id_proof_type
                    }
                    for m in b.guest_members.all()
                ],
                "payments": [
                    {
                        "id": str(p.id),
                        "amount": float(p.amount),
                        "payment_method": p.payment_method,
                        "payment_status": p.payment_status,
                        "razorpay_payment_id": p.razorpay_payment_id,
                        "payment_date": p.payment_date.strftime("%Y-%m-%d %H:%M") if p.payment_date else None
                    }
                    for p in b.payments.all()
                ]
            }

            return Response(
                success_response(data=data, message="Booking details fetched successfully."),
                status=status.HTTP_200_OK
            )
        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class GuestCancelBookingView(APIView):
    """
    POST /guest/bookings/<booking_id>/cancel/
    Guest cancels a pending booking.
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request, booking_id):
        try:
            user = request.user
            try:
                b = Booking.objects.prefetch_related('room').get(
                    Q(id=booking_id) & (
                        Q(booked_by_user=user) | Q(guest__email=user.email) | Q(guest__phone=user.mobile)
                    )
                )
            except Booking.DoesNotExist:
                return Response(
                    error_response(message="Booking not found", errors="The specified booking does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            if b.status in [BookingStatusChoices.CHECKED_IN, BookingStatusChoices.CHECKED_OUT]:
                return Response(
                    error_response(
                        message="Cannot cancel",
                        errors=f"Booking cannot be cancelled because it is already {b.status.replace('_', ' ')}."
                    ),
                    status=status.HTTP_400_BAD_REQUEST
                )

            b.status = BookingStatusChoices.CANCELLED
            b.save(update_fields=['status'])

            # Free up rooms
            for room in b.room.all():
                if room.status != RoomStatusChoices.MAINTENANCE:
                    room.status = RoomStatusChoices.VACANT
                    room.save(update_fields=['status'])

            # Real-Time WebSockets: Broadcast room freed so guests can immediately book it
            if b.hotel:
                broadcast_room_availability_change(
                    hotel_id=b.hotel.id,
                    room_ids=[room.id for room in b.room.all()],
                    room_numbers=[room.room_number for room in b.room.all()],
                    event="room_freed"
                )

            return Response(
                success_response(
                    message="Booking cancelled successfully.",
                    data={"booking_id": str(b.id), "status": b.status}
                ),
                status=status.HTTP_200_OK
            )
        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class GuestPaymentsHistoryView(APIView):
    """
    GET /guest/payments/
    Lists all payment transactions for the authenticated guest.
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            user = request.user
            payments = BookingPayment.objects.filter(
                Q(user=user) |
                Q(booking__booked_by_user=user) |
                Q(booking__guest__email=user.email)
            ).select_related('booking', 'booking__hotel').order_by('-created_at')

            data = [
                {
                    "id": str(p.id),
                    "booking_id": str(p.booking.id),
                    "booking_code": p.booking.custom_booking_code,
                    "hotel_name": p.booking.hotel.name if p.booking.hotel else "N/A",
                    "hotel_city": p.booking.hotel.city if p.booking.hotel else "N/A",
                    "amount": float(p.amount),
                    "payment_method": p.payment_method,
                    "payment_status": p.payment_status,
                    "razorpay_order_id": p.razorpay_order_id,
                    "razorpay_payment_id": p.razorpay_payment_id,
                    "payment_date": p.payment_date.strftime("%Y-%m-%d %H:%M") if p.payment_date else None
                }
                for p in payments
            ]

            return Response(
                success_response(data=data, message="Guest payments fetched successfully."),
                status=status.HTTP_200_OK
            )
        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class GuestProfileView(APIView):
    """
    GET, PUT /guest/profile/
    Get and update guest profile information.
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        return Response(
            success_response(
                data={
                    "id": str(user.id),
                    "full_name": user.full_name,
                    "email": user.email,
                    "mobile": user.mobile,
                    "gender": user.gender,
                    "role": user.role,
                    "address": user.address or "",
                    "state": user.state or "",
                    "pincode": user.pincode or "",
                    "created_at": user.created_at.strftime("%Y-%m-%d")
                },
                message="Guest profile fetched."
            ),
            status=status.HTTP_200_OK
        )

    def put(self, request):
        user = request.user
        data = request.data

        if "full_name" in data and str(data["full_name"]).strip():
            user.full_name = str(data["full_name"]).strip()
        if "mobile" in data and str(data["mobile"]).strip():
            user.mobile = str(data["mobile"]).strip()
        if "gender" in data and data["gender"] in [GenderChoices.MALE, GenderChoices.FEMALE, GenderChoices.OTHERS]:
            user.gender = data["gender"]
        if "address" in data:
            user.address = data["address"]
        if "state" in data:
            user.state = data["state"]
        if "pincode" in data:
            user.pincode = data["pincode"]

        user.save()

        return Response(
            success_response(
                data={
                    "id": str(user.id),
                    "full_name": user.full_name,
                    "email": user.email,
                    "mobile": user.mobile,
                    "gender": user.gender,
                },
                message="Profile updated successfully."
            ),
            status=status.HTTP_200_OK
        )
