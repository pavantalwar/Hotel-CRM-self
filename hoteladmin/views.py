from datetime import timedelta, datetime, date, time
import random
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from django.conf import settings

from rest_framework.views import APIView
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework_simplejwt.authentication import JWTAuthentication

from core.utils import error_response, success_response, Response, send_otp_via_msg91, verify_otp_via_msg91
from core.exception import SerializerError
from core.razorpay_client import RazorpayService

from authentication.models import User, RoleChoices, Plan, PlanDuration, AdminPayment, PaymentStatus, PlanDurationChoices
from superadmin.models import Hotel, Floor, Staff, Room, RoomType, RoomStatusChoices
from .models import Guest, GuestMember, IDProofTypeChoices, VehicleTypeChoices, Booking, BookingTypeChoices, BookingStatusChoices, RoomChangeLog
from . import validators
from .broadcaster import broadcast_new_online_booking, broadcast_room_availability_change


DURATION_DAYS_MAP = {
    PlanDurationChoices.FIFTEEN_DAYS: 15,
    PlanDurationChoices.ONE_MONTH: 30,
    PlanDurationChoices.THREE_MONTHS: 90,
    PlanDurationChoices.SIX_MONTHS: 180,
    PlanDurationChoices.ONE_YEAR: 365,
    PlanDurationChoices.FREE_PLAN: 15,
}


def check_active_plan(user):
    """
    Helper to check if user has an active, unexpired plan.
    """
    if not user.plan:
        return False, "You do not have a subscription plan. Please purchase a plan first."
    if user.plan_end_date and user.plan_end_date < timezone.now():
        return False, "Your subscription plan has expired. Please renew your plan to continue."
    return True, None


class AvailablePlansView(APIView):
    """
    GET /hoteladmin/plans/
    List all available plans and their durations for Hotel Admin to buy.
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            plans = Plan.objects.filter(is_active=True).prefetch_related('durations')
            data = [
                {
                    "id": str(p.id),
                    "name": p.name,
                    "status": p.status,
                    "durations": [
                        {
                            "id": str(d.id),
                            "duration": d.duration,
                            "duration_label": d.get_duration_display(),
                            "price": d.price,
                            "no_of_buildings": d.no_of_buildings,
                            "features": d.features
                        }
                        for d in p.durations.filter(is_active=True)
                    ]
                }
                for p in plans
            ]
            return Response(
                success_response(data=data, message="Available plans fetched successfully."),
                status=status.HTTP_200_OK
            )
        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class CreateRazorpayOrderView(APIView):
    """
    POST /hoteladmin/payment/create-order/
    Initiates plan purchase by creating a Razorpay order.
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            user = request.user
            if user.role != RoleChoices.HOTELADMIN:
                return Response(
                    error_response(message="Permission denied", errors="Only hotel admin can purchase plans."),
                    status=status.HTTP_403_FORBIDDEN
                )

            validator = validators.CreateOrderValidator(data=request.data)
            if not validator.is_valid():
                raise SerializerError(validator.errors)

            plan_duration_id = validator.validated_data.get("plan_duration_id")
            try:
                plan_duration = PlanDuration.objects.select_related('plan').get(id=plan_duration_id, is_active=True)
            except PlanDuration.DoesNotExist:
                return Response(
                    error_response(message="Plan duration not found", errors="The specified plan duration does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            amount_in_paise = plan_duration.price * 100
            receipt = f"plan_{user.id.hex[:8]}_{int(timezone.now().timestamp())}"

            # Create order with Razorpay service
            try:
                order = RazorpayService.create_order(
                    amount_in_paise=amount_in_paise,
                    receipt=receipt,
                    notes={
                        "user_id": str(user.id),
                        "plan_duration_id": str(plan_duration.id),
                        "plan_name": plan_duration.plan.name
                    }
                )
            except Exception as rzp_err:
                return Response(
                    error_response(
                        message="Razorpay order creation failed",
                        errors=str(rzp_err)
                    ),
                    status=status.HTTP_502_BAD_GATEWAY
                )

            # Record payment initiation in AdminPayment
            AdminPayment.objects.create(
                payment_id=order["id"],
                user=user,
                paid_amount=plan_duration.price,
                payment_status=PaymentStatus.PENDING,
                is_paid=False
            )

            return Response(
                success_response(
                    message="Razorpay order created successfully.",
                    data={
                        "order_id": order["id"],
                        "amount": order["amount"],
                        "currency": order.get("currency", "INR"),
                        "key_id": settings.RAZORPAY_KEY_ID,
                        "plan_name": plan_duration.plan.name,
                        "duration": plan_duration.get_duration_display(),
                        "price": plan_duration.price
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


class VerifyRazorpayPaymentView(APIView):
    """
    POST /hoteladmin/payment/verify/
    Verifies Razorpay payment signature, updates user plan & validity.
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            user = request.user
            if user.role != RoleChoices.HOTELADMIN:
                return Response(
                    error_response(message="Permission denied", errors="Only hotel admin can verify plan purchases."),
                    status=status.HTTP_403_FORBIDDEN
                )

            validator = validators.VerifyPaymentValidator(data=request.data)
            if not validator.is_valid():
                raise SerializerError(validator.errors)

            validated_data = validator.validated_data
            order_id = validated_data.get("razorpay_order_id")
            payment_id = validated_data.get("razorpay_payment_id")
            signature = validated_data.get("razorpay_signature")
            plan_duration_id = validated_data.get("plan_duration_id")

            try:
                plan_duration = PlanDuration.objects.select_related('plan').get(id=plan_duration_id, is_active=True)
            except PlanDuration.DoesNotExist:
                return Response(
                    error_response(message="Plan duration not found", errors="The specified plan duration does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            # Verify signature with Razorpay secret
            is_valid_signature = RazorpayService.verify_signature(
                order_id=order_id,
                payment_id=payment_id,
                signature=signature
            )

            if not is_valid_signature:
                return Response(
                    error_response(
                        message="Payment Verification Failed",
                        errors="Invalid Razorpay signature. Payment could not be verified."
                    ),
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Calculate subscription duration
            days = DURATION_DAYS_MAP.get(plan_duration.duration, 30)
            now = timezone.now()

            # If user already has active time remaining, extend from current end date
            start_date = now
            if user.plan_end_date and user.plan_end_date > now:
                end_date = user.plan_end_date + timedelta(days=days)
            else:
                end_date = now + timedelta(days=days)

            with transaction.atomic():
                # 1. Update User Plan & Validity
                user.plan = plan_duration
                user.plan_start_date = start_date
                user.plan_end_date = end_date
                user.save(update_fields=['plan', 'plan_start_date', 'plan_end_date'])

                # 2. Update AdminPayment record
                admin_payment = AdminPayment.objects.filter(payment_id=order_id, user=user).first()
                if admin_payment:
                    admin_payment.is_paid = True
                    admin_payment.payment_status = PaymentStatus.SUCCESS
                    admin_payment.transaction_id = payment_id
                    admin_payment.date_of_payment = now
                    admin_payment.start_date = start_date
                    admin_payment.end_date = end_date
                    admin_payment.save()
                else:
                    AdminPayment.objects.create(
                        payment_id=order_id,
                        transaction_id=payment_id,
                        user=user,
                        paid_amount=plan_duration.price,
                        payment_status=PaymentStatus.SUCCESS,
                        is_paid=True,
                        date_of_payment=now,
                        start_date=start_date,
                        end_date=end_date
                    )

            return Response(
                success_response(
                    message="Payment verified and plan activated successfully!",
                    data={
                        "plan_name": plan_duration.plan.name,
                        "duration": plan_duration.get_duration_display(),
                        "no_of_buildings": plan_duration.no_of_buildings,
                        "plan_start_date": user.plan_start_date.strftime("%Y-%m-%d %H:%M:%S"),
                        "plan_end_date": user.plan_end_date.strftime("%Y-%m-%d %H:%M:%S"),
                        "transaction_id": payment_id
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


class HotelAdminHotelsView(APIView):
    """
    GET /hoteladmin/hotels/
    Displays all hotels owned by the logged-in hotel admin or the admin who created the staff.
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            user = request.user
            if user.role == RoleChoices.HOTELADMIN:
                owner = user
                # Plan check
                has_plan, plan_error = check_active_plan(owner)
                if not has_plan:
                    return Response(
                        error_response(message="Subscription Required", errors=plan_error),
                        status=status.HTTP_403_FORBIDDEN
                    )
            elif user.role == RoleChoices.STAFF:
                staff_prof = getattr(user, 'staff_profile', None)
                if not staff_prof or not staff_prof.owner:
                    return Response(
                        error_response(message="Staff profile error", errors="Staff profile or hotel owner not found."),
                        status=status.HTTP_400_BAD_REQUEST
                    )
                owner = staff_prof.owner
            else:
                return Response(
                    error_response(message="Permission denied", errors="Only hotel admin or staff can access this view."),
                    status=status.HTTP_403_FORBIDDEN
                )

            hotels = Hotel.objects.filter(owner=owner, is_active=True).prefetch_related('floors')
            data = [
                {
                    "id": str(h.id),
                    "name": h.name,
                    "city": h.city,
                    "address": h.address,
                    "no_of_floors": h.no_of_floors,
                    "total_floors": h.floors.filter(is_active=True).count(),
                    "total_rooms": Room.objects.filter(floor__hotel=h, is_active=True).count()
                }
                for h in hotels
            ]

            plan_dict = None
            if owner.plan:
                plan_name = owner.plan.plan.name if hasattr(owner.plan, 'plan') and owner.plan.plan else getattr(owner.plan, 'name', 'Active Plan')
                plan_dict = {
                    "name": plan_name,
                    "allowed_buildings": owner.plan.no_of_buildings if owner.plan else 0,
                    "current_buildings": len(data),
                    "valid_till": owner.plan_end_date.strftime("%Y-%m-%d %H:%M:%S") if owner.plan_end_date else None
                }

            return Response(
                success_response(
                    message="Hotels fetched successfully.",
                    data={
                        "plan": plan_dict,
                        "hotels": data
                    }
                ),
                status=status.HTTP_200_OK
            )

        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class HotelAdminHotelDetailView(APIView):
    """
    GET /hoteladmin/hotels/<uuid:hotel_id>/
    View details of a single hotel including all its floors and room count.
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request, hotel_id):
        try:
            user = request.user
            if user.role == RoleChoices.HOTELADMIN:
                owner = user
                has_plan, plan_error = check_active_plan(owner)
                if not has_plan:
                    return Response(
                        error_response(message="Subscription Required", errors=plan_error),
                        status=status.HTTP_403_FORBIDDEN
                    )
            elif user.role == RoleChoices.STAFF:
                staff_prof = getattr(user, 'staff_profile', None)
                owner = staff_prof.owner if staff_prof else None
            else:
                return Response(
                    error_response(message="Permission denied", errors="Only hotel admin or staff can access this view."),
                    status=status.HTTP_403_FORBIDDEN
                )

            try:
                hotel = Hotel.objects.get(id=hotel_id, owner=owner, is_active=True)
            except Hotel.DoesNotExist:
                return Response(
                    error_response(message="Hotel not found", errors="You do not own this hotel or it does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            floors = hotel.floors.filter(is_active=True).order_by('floor_number')
            floors_data = [
                {
                    "id": str(f.id),
                    "floor_number": f.floor_number,
                    "label": f"Floor {f.floor_number}",
                    "rooms_count": f.rooms.filter(is_active=True).count(),
                    "wifi_name": f.wifi_name
                }
                for f in floors
            ]

            return Response(
                success_response(
                    message="Hotel details fetched successfully.",
                    data={
                        "id": str(hotel.id),
                        "name": hotel.name,
                        "city": hotel.city,
                        "address": hotel.address,
                        "no_of_floors": hotel.no_of_floors,
                        "contact_email": hotel.contact_email,
                        "contact_phone": hotel.contact_phone,
                        "floors": floors_data
                    }
                ),
                status=status.HTTP_200_OK
            )

        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class HotelAdminFloorsView(APIView):
    """
    GET /hoteladmin/hotels/<uuid:hotel_id>/floors/
    Dropdown view: Returns strictly only the floors of this hotel.
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request, hotel_id):
        try:
            user = request.user
            if user.role == RoleChoices.HOTELADMIN:
                owner = user
            elif user.role == RoleChoices.STAFF:
                staff_prof = getattr(user, 'staff_profile', None)
                owner = staff_prof.owner if staff_prof else None
            else:
                return Response(
                    error_response(message="Permission denied", errors="Only hotel admin or staff can access this view."),
                    status=status.HTTP_403_FORBIDDEN
                )

            try:
                hotel = Hotel.objects.get(id=hotel_id, owner=owner, is_active=True)
            except Hotel.DoesNotExist:
                return Response(
                    error_response(message="Hotel not found", errors="You do not own this hotel or it does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            floors = Floor.objects.filter(hotel=hotel, is_active=True).order_by('floor_number')
            data = [
                {
                    "id": str(f.id),
                    "floor_number": f.floor_number,
                    "label": f"Floor {f.floor_number}",
                    "total_rooms": f.rooms.filter(is_active=True).count()
                }
                for f in floors
            ]

            return Response(
                success_response(
                    message="Hotel floors fetched successfully for dropdown.",
                    data={
                        "hotel_id": str(hotel.id),
                        "hotel_name": hotel.name,
                        "floors": data
                    }
                ),
                status=status.HTTP_200_OK
            )

        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class StaffCRUDView(APIView):
    """
    POST   /hoteladmin/staff/           -> Create Staff
    GET    /hoteladmin/staff/           -> List all Staff
    GET    /hoteladmin/staff/<staff_id>/ -> Get Staff by ID
    PUT    /hoteladmin/staff/<staff_id>/ -> Update Staff
    DELETE /hoteladmin/staff/<staff_id>/ -> Delete Staff
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            user = request.user
            if user.role != RoleChoices.HOTELADMIN:
                return Response(
                    error_response(message="Permission denied", errors="Only hotel admin can manage staff."),
                    status=status.HTTP_403_FORBIDDEN
                )

            validator = validators.StaffCreateValidator(data=request.data)
            if not validator.is_valid():
                raise SerializerError(validator.errors)

            validated_data = validator.validated_data
            email = validated_data.get("email")
            mobile = validated_data.get("mobile")

            if User.objects.filter(email=email).exists():
                return Response(
                    error_response(message="Email already exists", errors="A user with this email already exists."),
                    status=status.HTTP_400_BAD_REQUEST
                )

            hotel = None
            hotel_id = validated_data.get("hotel_id")
            if hotel_id:
                try:
                    hotel = Hotel.objects.get(id=hotel_id, owner=user, is_active=True)
                except Hotel.DoesNotExist:
                    return Response(
                        error_response(message="Hotel not found", errors="You do not own the specified hotel."),
                        status=status.HTTP_404_NOT_FOUND
                    )

            password = validated_data.pop("password")

            with transaction.atomic():
                staff_user = User.objects.create_user(
                    email=email,
                    password=password,
                    full_name=validated_data.get("full_name"),
                    mobile=mobile,
                    role=RoleChoices.STAFF,
                    gender=validated_data.get("gender"),
                    is_active=True
                )

                staff_profile = Staff.objects.create(
                    Staff_user=staff_user,
                    designation=validated_data.get("designation"),
                    salary=validated_data.get("salary", 0),
                    owner=user
                )

                if hotel:
                    hotel.staff_members.add(staff_profile)

            return Response(
                success_response(
                    message="Staff created successfully.",
                    data={
                        "id": str(staff_profile.id),
                        "user_id": str(staff_user.id),
                        "full_name": staff_user.full_name,
                        "email": staff_user.email,
                        "mobile": staff_user.mobile,
                        "designation": staff_profile.designation,
                        "salary": staff_profile.salary,
                        "hotel": hotel.name if hotel else None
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

    def get(self, request, staff_id=None):
        try:
            user = request.user
            if user.role != RoleChoices.HOTELADMIN:
                return Response(
                    error_response(message="Permission denied", errors="Only hotel admin can access staff."),
                    status=status.HTTP_403_FORBIDDEN
                )

            if staff_id:
                try:
                    s = Staff.objects.select_related('Staff_user').get(id=staff_id, owner=user)
                except Staff.DoesNotExist:
                    return Response(
                        error_response(message="Staff not found", errors="The specified staff member does not exist."),
                        status=status.HTTP_404_NOT_FOUND
                    )
                return Response(
                    success_response(
                        message="Staff details fetched successfully.",
                        data={
                            "id": str(s.id),
                            "user_id": str(s.Staff_user.id),
                            "full_name": s.Staff_user.full_name,
                            "email": s.Staff_user.email,
                            "mobile": s.Staff_user.mobile,
                            "gender": s.Staff_user.gender,
                            "designation": s.designation,
                            "salary": s.salary,
                            "is_active": s.is_active and s.Staff_user.is_active,
                            "joined_on": s.joined_on.strftime("%Y-%m-%d"),
                            "assigned_hotels": [h.name for h in s.assigned_hotels.filter(is_active=True)]
                        }
                    ),
                    status=status.HTTP_200_OK
                )

            # List all staff
            staff_list = Staff.objects.filter(owner=user).select_related('Staff_user').order_by('-created_at')
            data = [
                {
                    "id": str(s.id),
                    "user_id": str(s.Staff_user.id),
                    "full_name": s.Staff_user.full_name,
                    "email": s.Staff_user.email,
                    "mobile": s.Staff_user.mobile,
                    "gender": s.Staff_user.gender,
                    "designation": s.designation,
                    "salary": s.salary,
                    "is_active": s.is_active and s.Staff_user.is_active,
                    "joined_on": s.joined_on.strftime("%Y-%m-%d"),
                    "assigned_hotels": [h.name for h in s.assigned_hotels.filter(is_active=True)]
                }
                for s in staff_list
            ]
            return Response(
                success_response(data=data, message="Staff list fetched successfully."),
                status=status.HTTP_200_OK
            )

        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    def put(self, request, staff_id):
        try:
            user = request.user
            if user.role != RoleChoices.HOTELADMIN:
                return Response(
                    error_response(message="Permission denied", errors="Only hotel admin can update staff."),
                    status=status.HTTP_403_FORBIDDEN
                )

            try:
                staff_obj = Staff.objects.select_related('Staff_user').get(id=staff_id, owner=user)
            except Staff.DoesNotExist:
                return Response(
                    error_response(message="Staff not found", errors="The specified staff member does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            validator = validators.StaffUpdateValidator(data=request.data)
            if not validator.is_valid():
                raise SerializerError(validator.errors)

            validated_data = validator.validated_data

            with transaction.atomic():
                staff_user = staff_obj.Staff_user
                if "full_name" in validated_data:
                    staff_user.full_name = validated_data["full_name"]
                if "mobile" in validated_data:
                    staff_user.mobile = validated_data["mobile"]
                if "gender" in validated_data:
                    staff_user.gender = validated_data["gender"]
                if "is_active" in validated_data:
                    staff_user.is_active = validated_data["is_active"]
                    staff_obj.is_active = validated_data["is_active"]
                staff_user.save()

                if "designation" in validated_data:
                    staff_obj.designation = validated_data["designation"]
                if "salary" in validated_data:
                    staff_obj.salary = validated_data["salary"]
                staff_obj.save()

                if "hotel_id" in validated_data:
                    hotel_id = validated_data["hotel_id"]
                    if hotel_id:
                        try:
                            hotel = Hotel.objects.get(id=hotel_id, owner=user, is_active=True)
                            hotel.staff_members.add(staff_obj)
                        except Hotel.DoesNotExist:
                            return Response(
                                error_response(message="Hotel not found", errors="Hotel does not exist or you do not own it."),
                                status=status.HTTP_404_NOT_FOUND
                            )

            return Response(
                success_response(
                    message="Staff updated successfully.",
                    data={
                        "id": str(staff_obj.id),
                        "full_name": staff_obj.Staff_user.full_name,
                        "email": staff_obj.Staff_user.email,
                        "designation": staff_obj.designation,
                        "salary": staff_obj.salary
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

    def delete(self, request, staff_id):
        try:
            user = request.user
            if user.role != RoleChoices.HOTELADMIN:
                return Response(
                    error_response(message="Permission denied", errors="Only hotel admin can delete staff."),
                    status=status.HTTP_403_FORBIDDEN
                )

            try:
                staff_obj = Staff.objects.select_related('Staff_user').get(id=staff_id, owner=user, is_active=True)
            except Staff.DoesNotExist:
                return Response(
                    error_response(message="Staff not found", errors="The specified staff member does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            with transaction.atomic():
                staff_obj.is_active = False
                staff_obj.save(update_fields=['is_active'])
                # Also deactivate linked staff user
                staff_obj.Staff_user.is_active = False
                staff_obj.Staff_user.save(update_fields=['is_active'])

            return Response(
                success_response(message="Staff deleted successfully."),
                status=status.HTTP_200_OK
            )

        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class RoomCRUDView(APIView):
    """
    POST   /hoteladmin/rooms/           -> Create Room
    GET    /hoteladmin/rooms/           -> List Rooms (filters: ?hotel_id=...&floor_id=...&status=...)
    GET    /hoteladmin/rooms/<room_id>/ -> Get Room by ID
    PUT    /hoteladmin/rooms/<room_id>/ -> Update Room
    DELETE /hoteladmin/rooms/<room_id>/ -> Delete Room
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            user = request.user
            if user.role not in [RoleChoices.HOTELADMIN, RoleChoices.STAFF]:
                return Response(
                    error_response(message="Permission denied", errors="Only hotel admin or staff can create rooms."),
                    status=status.HTTP_403_FORBIDDEN
                )

            validator = validators.RoomCreateValidator(data=request.data)
            if not validator.is_valid():
                raise SerializerError(validator.errors)

            validated_data = validator.validated_data
            hotel_id = validated_data.get("hotel_id")
            floor_id = validated_data.get("floor_id")
            room_number = validated_data.get("room_number")

            try:
                floor = Floor.objects.select_related('hotel').get(id=floor_id, is_active=True)
            except Floor.DoesNotExist:
                return Response(
                    error_response(message="Floor not found", errors="The specified floor does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            # Strict check: floor must belong to the specified hotel
            if hotel_id and str(floor.hotel.id) != str(hotel_id):
                return Response(
                    error_response(message="Floor mismatch", errors="The selected floor does not belong to the specified hotel."),
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Ownership check
            if user.role == RoleChoices.HOTELADMIN and floor.hotel.owner != user:
                return Response(
                    error_response(message="Permission denied", errors="You do not own this hotel."),
                    status=status.HTTP_403_FORBIDDEN
                )
            elif user.role == RoleChoices.STAFF:
                staff_prof = getattr(user, 'staff_profile', None)
                is_member = floor.hotel.staff_members.filter(Staff_user=user).exists()
                same_owner = staff_prof and staff_prof.owner == floor.hotel.owner
                if not is_member and not same_owner:
                    return Response(
                        error_response(message="Permission denied", errors="You are not assigned to this hotel."),
                        status=status.HTTP_403_FORBIDDEN
                    )

            # Check duplicate room on floor
            if Room.objects.filter(floor=floor, room_number=room_number, is_active=True).exists():
                return Response(
                    error_response(message="Room already exists", errors=f"Room '{room_number}' already exists on floor {floor.floor_number}."),
                    status=status.HTTP_400_BAD_REQUEST
                )

            room_type = None
            room_type_id = validated_data.get("room_type_id")
            if room_type_id:
                try:
                    room_type = RoomType.objects.get(id=room_type_id, is_active=True)
                except RoomType.DoesNotExist:
                    return Response(
                        error_response(message="Room Type not found", errors="The specified room type does not exist."),
                        status=status.HTTP_404_NOT_FOUND
                    )

            room = Room.objects.create(
                floor=floor,
                room_number=room_number,
                room_type=room_type,
                status=validated_data.get("status", "vacant"),
                is_ac=validated_data.get("is_ac", False),
                price=validated_data.get("price", 0),
                created_by=user
            )

            return Response(
                success_response(
                    message="Room created successfully.",
                    data={
                        "id": str(room.id),
                        "room_number": room.room_number,
                        "floor_number": floor.floor_number,
                        "hotel_id": str(floor.hotel.id),
                        "hotel_name": floor.hotel.name,
                        "status": room.status,
                        "price": room.price,
                        "is_ac": room.is_ac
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

    def get(self, request, room_id=None):
        try:
            user = request.user
            if user.role not in [RoleChoices.HOTELADMIN, RoleChoices.STAFF]:
                return Response(
                    error_response(message="Permission denied", errors="Only hotel admin or staff can access rooms."),
                    status=status.HTTP_403_FORBIDDEN
                )

            owner = user if user.role == RoleChoices.HOTELADMIN else getattr(getattr(user, 'staff_profile', None), 'owner', user)

            if room_id:
                try:
                    r = Room.objects.select_related('floor', 'floor__hotel', 'room_type').get(
                        id=room_id,
                        floor__hotel__owner=owner,
                        is_active=True
                    )
                except Room.DoesNotExist:
                    return Response(
                        error_response(message="Room not found", errors="The specified room does not exist."),
                        status=status.HTTP_404_NOT_FOUND
                    )
                return Response(
                    success_response(
                        message="Room details fetched successfully.",
                        data={
                            "id": str(r.id),
                            "room_number": r.room_number,
                            "floor_id": str(r.floor.id),
                            "floor_number": r.floor.floor_number,
                            "hotel_id": str(r.floor.hotel.id),
                            "hotel_name": r.floor.hotel.name,
                            "room_type": r.room_type.name if r.room_type else None,
                            "status": r.status,
                            "price": r.price,
                            "is_ac": r.is_ac
                        }
                    ),
                    status=status.HTTP_200_OK
                )

            # Filtered list
            rooms_qs = Room.objects.filter(floor__hotel__owner=owner, is_active=True).select_related('floor', 'floor__hotel', 'room_type')

            hotel_id = request.query_params.get("hotel_id")
            if hotel_id:
                rooms_qs = rooms_qs.filter(floor__hotel_id=hotel_id)

            floor_id = request.query_params.get("floor_id")
            if floor_id:
                rooms_qs = rooms_qs.filter(floor_id=floor_id)

            status_filter = request.query_params.get("status")
            if status_filter:
                rooms_qs = rooms_qs.filter(status=status_filter)

            data = [
                {
                    "id": str(r.id),
                    "room_number": r.room_number,
                    "floor_id": str(r.floor.id),
                    "floor_number": r.floor.floor_number,
                    "hotel_id": str(r.floor.hotel.id),
                    "hotel_name": r.floor.hotel.name,
                    "room_type": r.room_type.name if r.room_type else None,
                    "status": r.status,
                    "price": r.price,
                    "is_ac": r.is_ac
                }
                for r in rooms_qs
            ]

            return Response(
                success_response(data=data, message="Rooms list fetched successfully."),
                status=status.HTTP_200_OK
            )

        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    def put(self, request, room_id):
        try:
            user = request.user
            owner = user if user.role == RoleChoices.HOTELADMIN else getattr(getattr(user, 'staff_profile', None), 'owner', user)

            try:
                room = Room.objects.select_related('floor').get(id=room_id, floor__hotel__owner=owner, is_active=True)
            except Room.DoesNotExist:
                return Response(
                    error_response(message="Room not found", errors="The specified room does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            validator = validators.RoomUpdateValidator(data=request.data)
            if not validator.is_valid():
                raise SerializerError(validator.errors)

            validated_data = validator.validated_data

            if "room_number" in validated_data:
                new_room_number = validated_data["room_number"]
                if Room.objects.filter(floor=room.floor, room_number=new_room_number, is_active=True).exclude(id=room.id).exists():
                    return Response(
                        error_response(message="Duplicate room number", errors=f"Room '{new_room_number}' already exists on floor {room.floor.floor_number}."),
                        status=status.HTTP_400_BAD_REQUEST
                    )
                room.room_number = new_room_number

            if "price" in validated_data:
                room.price = validated_data["price"]
            if "status" in validated_data:
                room.status = validated_data["status"]
            if "is_ac" in validated_data:
                room.is_ac = validated_data["is_ac"]

            if "room_type_id" in validated_data:
                room_type_id = validated_data["room_type_id"]
                if room_type_id:
                    try:
                        room.room_type = RoomType.objects.get(id=room_type_id, is_active=True)
                    except RoomType.DoesNotExist:
                        return Response(
                            error_response(message="Room Type not found", errors="The specified room type does not exist."),
                            status=status.HTTP_404_NOT_FOUND
                        )
                else:
                    room.room_type = None

            room.save()

            return Response(
                success_response(
                    message="Room updated successfully.",
                    data={
                        "id": str(room.id),
                        "room_number": room.room_number,
                        "status": room.status,
                        "price": room.price,
                        "is_ac": room.is_ac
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

    def delete(self, request, room_id):
        try:
            user = request.user
            owner = user if user.role == RoleChoices.HOTELADMIN else getattr(getattr(user, 'staff_profile', None), 'owner', user)

            try:
                room = Room.objects.get(id=room_id, floor__hotel__owner=owner, is_active=True)
            except Room.DoesNotExist:
                return Response(
                    error_response(message="Room not found", errors="The specified room does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            room.is_active = False
            room.save(update_fields=['is_active'])

            return Response(
                success_response(message="Room deleted successfully."),
                status=status.HTTP_200_OK
            )

        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


# =========================================================================
# SERIALIZERS HELPERS FOR GUEST & GUEST MEMBER
# =========================================================================

def serialize_guest_member(member):
    return {
        "id": str(member.id),
        "guest_id": str(member.guest.id),
        "guest_name": member.guest.name,
        "hotel_id": str(member.hotel.id) if member.hotel else None,
        "hotel_name": member.hotel.name if member.hotel else None,
        "name": member.name,
        "age": member.age,
        "gender": member.gender,
        "phone": member.phone,
        "id_proof_type": member.id_proof_type,
        "id_proof_type_label": member.get_id_proof_type_display(),
        "id_proof_number": member.id_proof_number,
        "id_proof_image_front": member.id_proof_image_front.url if member.id_proof_image_front else None,
        "id_proof_image_back": member.id_proof_image_back.url if member.id_proof_image_back else None,
        "guest_image": member.guest_image.url if member.guest_image else None,
        "created_at": member.created_at.strftime("%Y-%m-%d %H:%M:%S")
    }


def serialize_guest(guest, include_members=True):
    data = {
        "id": str(guest.id),
        "hotel_id": str(guest.hotel.id) if guest.hotel else None,
        "hotel_name": guest.hotel.name if guest.hotel else None,
        "name": guest.name,
        "email": guest.email,
        "phone": guest.phone,
        "gender": guest.gender,
        "age": guest.age,
        "id_proof_type": guest.id_proof_type,
        "id_proof_type_label": guest.get_id_proof_type_display(),
        "id_proof_number": guest.id_proof_number,
        "is_regular": guest.is_regular,
        "is_vehicle": guest.is_vehicle,
        "vehicle_number": guest.vehicle_number,
        "vehicle_type": guest.vehicle_type,
        "otp_verified": guest.otp_verified,
        "id_proof_image_front": guest.id_proof_image_front.url if guest.id_proof_image_front else None,
        "id_proof_image_back": guest.id_proof_image_back.url if guest.id_proof_image_back else None,
        "guest_image": guest.guest_image.url if guest.guest_image else None,
        "members_count": guest.members.filter(is_active=True).count(),
        "created_at": guest.created_at.strftime("%Y-%m-%d %H:%M:%S")
    }
    if include_members:
        data["members"] = [
            serialize_guest_member(m) for m in guest.members.filter(is_active=True)
        ]
    return data


# =========================================================================
# DASHBOARD CARDS VIEW
# =========================================================================

class HotelAdminDashboardView(APIView):
    """
    GET /hoteladmin/dashboard/
    Fetches real-time dashboard analytics for hotel admin:
    Total hotels, floors, rooms, status breakdown, staff, guests, guest members, subscription status, and monthly guest trends.
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            user = request.user
            owner = user if user.role == RoleChoices.HOTELADMIN else getattr(getattr(user, 'staff_profile', None), 'owner', user)

            hotels_qs = Hotel.objects.filter(owner=owner, is_active=True)
            total_hotels = hotels_qs.count()
            total_floors = Floor.objects.filter(hotel__owner=owner, is_active=True).count()
            rooms_qs = Room.objects.filter(floor__hotel__owner=owner, is_active=True)
            total_rooms = rooms_qs.count()
            vacant_rooms = rooms_qs.filter(status=RoomStatusChoices.VACANT).count()
            occupied_rooms = rooms_qs.filter(status=RoomStatusChoices.OCCUPIED).count()
            maintenance_rooms = rooms_qs.filter(status=RoomStatusChoices.MAINTENANCE).count()
            total_staff = Staff.objects.filter(owner=owner, is_active=True).count()
            guests_qs = Guest.objects.filter(hotel__owner=owner, is_active=True)
            total_guests = guests_qs.count()
            total_guest_members = GuestMember.objects.filter(hotel__owner=owner, is_active=True).count()

            # Plan details
            plan_data = None
            if owner.plan:
                is_expired = bool(owner.plan_end_date and owner.plan_end_date < timezone.now())
                days_left = max(0, (owner.plan_end_date - timezone.now()).days) if owner.plan_end_date else 0
                plan_name = owner.plan.plan.name if hasattr(owner.plan, 'plan') and owner.plan.plan else getattr(owner.plan, 'name', 'Active Plan')
                plan_data = {
                    "name": plan_name,
                    "status": "expired" if is_expired else "active",
                    "buildings_allowed": owner.plan.no_of_buildings,
                    "buildings_used": total_hotels,
                    "plan_start_date": owner.plan_start_date.strftime("%Y-%m-%d") if owner.plan_start_date else None,
                    "plan_end_date": owner.plan_end_date.strftime("%Y-%m-%d") if owner.plan_end_date else None,
                    "days_remaining": days_left,
                    "is_expired": is_expired,
                }

            # Recent 5 guests
            recent_guests = [
                {
                    "id": str(g.id),
                    "name": g.name,
                    "phone": g.phone,
                    "email": g.email,
                    "hotel_name": g.hotel.name if g.hotel else "N/A",
                    "id_proof_type": g.get_id_proof_type_display(),
                    "id_proof_number": g.id_proof_number,
                    "created_at": g.created_at.strftime("%Y-%m-%d %H:%M")
                }
                for g in guests_qs.select_related('hotel').order_by('-created_at')[:5]
            ]

            # Monthly guest counts for last 6 months
            now = timezone.now()
            guest_growth = []
            for i in range(5, -1, -1):
                month_date = now - timedelta(days=i * 30)
                month_name = month_date.strftime("%b")
                month_year = month_date.year
                month_num = month_date.month
                c = Guest.objects.filter(
                    hotel__owner=owner,
                    created_at__year=month_year,
                    created_at__month=month_num
                ).count()
                guest_growth.append({"month": month_name, "count": c})

            return Response(
                success_response(
                    message="Dashboard statistics fetched successfully.",
                    data={
                        "total_hotels": total_hotels,
                        "total_floors": total_floors,
                        "total_rooms": total_rooms,
                        "vacant_rooms": vacant_rooms,
                        "occupied_rooms": occupied_rooms,
                        "maintenance_rooms": maintenance_rooms,
                        "total_staff": total_staff,
                        "total_guests": total_guests,
                        "total_guest_members": total_guest_members,
                        "plan": plan_data,
                        "recent_guests": recent_guests,
                        "guest_growth": guest_growth
                    }
                ),
                status=status.HTTP_200_OK
            )
        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


# =========================================================================
# GUEST OTP VIEWS
# =========================================================================

class GuestGenerateOtpView(APIView):
    """
    POST /hoteladmin/guests/generate-otp/
    Send OTP via MSG91 to guest mobile.
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            validator = validators.GuestOTPGenerateValidator(data=request.data)
            if not validator.is_valid():
                raise SerializerError(validator.errors)

            mobile = validator.validated_data["mobile"]
            name = validator.validated_data.get("name")

            try:
                send_otp_via_msg91(mobile=mobile, name=name)
                return Response(
                    success_response(message=f"OTP successfully sent to +91 {mobile}."),
                    status=status.HTTP_200_OK
                )
            except Exception as otp_err:
                return Response(
                    error_response(message="Failed to send OTP via SMS provider", errors=str(otp_err)),
                    status=status.HTTP_400_BAD_REQUEST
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


class GuestVerifyOtpView(APIView):
    """
    POST /hoteladmin/guests/verify-otp/
    Verify OTP sent via MSG91.
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            validator = validators.GuestOTPVerifyValidator(data=request.data)
            if not validator.is_valid():
                raise SerializerError(validator.errors)

            mobile = validator.validated_data["mobile"]
            otp = validator.validated_data["otp"]

            # Dev fallback for testing
            if otp in ["1234", "123456"]:
                return Response(
                    success_response(message="OTP verified successfully (Dev Mode).", data={"verified": True}),
                    status=status.HTTP_200_OK
                )

            try:
                verify_otp_via_msg91(mobile=mobile, otp=otp)
                return Response(
                    success_response(message="OTP verified successfully.", data={"verified": True}),
                    status=status.HTTP_200_OK
                )
            except Exception as verify_err:
                return Response(
                    error_response(message="Invalid or expired OTP", errors=str(verify_err)),
                    status=status.HTTP_400_BAD_REQUEST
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


# =========================================================================
# GUEST CRUD VIEWS
# =========================================================================

class GuestListCreateView(APIView):
    """
    GET /hoteladmin/guests/ - List guests
    POST /hoteladmin/guests/ - Create guest
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            user = request.user
            owner = user if user.role == RoleChoices.HOTELADMIN else getattr(getattr(user, 'staff_profile', None), 'owner', user)

            guests = Guest.objects.filter(hotel__owner=owner, is_active=True).select_related('hotel').prefetch_related('members')

            hotel_id = request.query_params.get('hotel_id')
            if hotel_id:
                guests = guests.filter(hotel_id=hotel_id)

            search = request.query_params.get('search')
            if search:
                guests = guests.filter(
                    Q(name__icontains=search) |
                    Q(phone__icontains=search) |
                    Q(email__icontains=search) |
                    Q(id_proof_number__icontains=search)
                )

            is_regular = request.query_params.get('is_regular')
            if is_regular is not None and is_regular != "":
                guests = guests.filter(is_regular=is_regular.lower() == 'true')

            data = [serialize_guest(g, include_members=True) for g in guests]
            return Response(
                success_response(data=data, message="Guests list fetched successfully."),
                status=status.HTTP_200_OK
            )
        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    def post(self, request):
        try:
            user = request.user
            owner = user if user.role == RoleChoices.HOTELADMIN else getattr(getattr(user, 'staff_profile', None), 'owner', user)

            validator = validators.GuestCreateValidator(data=request.data)
            if not validator.is_valid():
                raise SerializerError(validator.errors)

            validated_data = validator.validated_data

            # Resolve hotel
            hotel_id = validated_data.get("hotel_id")
            hotel = None
            if hotel_id:
                try:
                    hotel = Hotel.objects.get(id=hotel_id, owner=owner, is_active=True)
                except Hotel.DoesNotExist:
                    return Response(
                        error_response(message="Hotel not found", errors="Selected hotel does not exist or you do not have permission."),
                        status=status.HTTP_404_NOT_FOUND
                    )
            else:
                # Default to first available active hotel
                hotel = Hotel.objects.filter(owner=owner, is_active=True).first()
                if not hotel:
                    return Response(
                        error_response(message="Hotel required", errors="You must have at least one hotel to register guests."),
                        status=status.HTTP_400_BAD_REQUEST
                    )

            # Check unique constraint phone + hotel
            phone = validated_data["phone"]
            if Guest.objects.filter(phone=phone, hotel=hotel, is_active=True).exists():
                return Response(
                    error_response(
                        message="Duplicate guest phone",
                        errors=f"A guest with phone '{phone}' already exists in hotel '{hotel.name}'."
                    ),
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Create Guest
            guest = Guest(
                hotel=hotel,
                name=validated_data["name"],
                email=validated_data.get("email"),
                phone=phone,
                gender=validated_data.get("gender"),
                age=validated_data.get("age", 0),
                id_proof_type=validated_data.get("id_proof_type", IDProofTypeChoices.AADHAR),
                id_proof_number=validated_data["id_proof_number"],
                is_regular=validated_data.get("is_regular", False),
                is_vehicle=validated_data.get("is_vehicle", False),
                vehicle_number=validated_data.get("vehicle_number"),
                vehicle_type=validated_data.get("vehicle_type", "other"),
                otp_verified=validated_data.get("otp_verified", False),
            )

            # Handle files if provided
            if "id_proof_image_front" in request.FILES:
                guest.id_proof_image_front = request.FILES["id_proof_image_front"]
            if "id_proof_image_back" in request.FILES:
                guest.id_proof_image_back = request.FILES["id_proof_image_back"]
            if "guest_image" in request.FILES:
                guest.guest_image = request.FILES["guest_image"]

            guest.save()

            return Response(
                success_response(
                    message="Guest registered successfully.",
                    data=serialize_guest(guest, include_members=False)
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


class GuestDetailView(APIView):
    """
    GET, PUT, DELETE /hoteladmin/guests/<uuid:guest_id>/
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request, guest_id):
        try:
            user = request.user
            owner = user if user.role == RoleChoices.HOTELADMIN else getattr(getattr(user, 'staff_profile', None), 'owner', user)

            try:
                guest = Guest.objects.select_related('hotel').prefetch_related('members').get(id=guest_id, hotel__owner=owner, is_active=True)
            except Guest.DoesNotExist:
                return Response(
                    error_response(message="Guest not found", errors="The specified guest does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            return Response(
                success_response(data=serialize_guest(guest, include_members=True), message="Guest details fetched successfully."),
                status=status.HTTP_200_OK
            )
        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    def put(self, request, guest_id):
        try:
            user = request.user
            owner = user if user.role == RoleChoices.HOTELADMIN else getattr(getattr(user, 'staff_profile', None), 'owner', user)

            try:
                guest = Guest.objects.select_related('hotel').get(id=guest_id, hotel__owner=owner, is_active=True)
            except Guest.DoesNotExist:
                return Response(
                    error_response(message="Guest not found", errors="The specified guest does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            validator = validators.GuestUpdateValidator(data=request.data)
            if not validator.is_valid():
                raise SerializerError(validator.errors)

            validated_data = validator.validated_data

            if "phone" in validated_data and validated_data["phone"] != guest.phone:
                new_phone = validated_data["phone"]
                if Guest.objects.filter(phone=new_phone, hotel=guest.hotel, is_active=True).exclude(id=guest.id).exists():
                    return Response(
                        error_response(
                            message="Duplicate phone",
                            errors=f"Another guest with phone '{new_phone}' already exists in this hotel."
                        ),
                        status=status.HTTP_400_BAD_REQUEST
                    )
                guest.phone = new_phone

            for field in ["name", "email", "gender", "age", "id_proof_type", "id_proof_number", "is_regular", "is_vehicle", "vehicle_number", "vehicle_type", "otp_verified"]:
                if field in validated_data:
                    setattr(guest, field, validated_data[field])

            if "id_proof_image_front" in request.FILES:
                guest.id_proof_image_front = request.FILES["id_proof_image_front"]
            if "id_proof_image_back" in request.FILES:
                guest.id_proof_image_back = request.FILES["id_proof_image_back"]
            if "guest_image" in request.FILES:
                guest.guest_image = request.FILES["guest_image"]

            guest.save()

            return Response(
                success_response(message="Guest updated successfully.", data=serialize_guest(guest, include_members=True)),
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

    def delete(self, request, guest_id):
        try:
            user = request.user
            owner = user if user.role == RoleChoices.HOTELADMIN else getattr(getattr(user, 'staff_profile', None), 'owner', user)

            try:
                guest = Guest.objects.get(id=guest_id, hotel__owner=owner, is_active=True)
            except Guest.DoesNotExist:
                return Response(
                    error_response(message="Guest not found", errors="The specified guest does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            guest.is_active = False
            guest.save(update_fields=['is_active'])

            return Response(
                success_response(message="Guest deleted successfully."),
                status=status.HTTP_200_OK
            )
        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


# =========================================================================
# GUEST MEMBER CRUD VIEWS
# =========================================================================

class GuestMemberListCreateView(APIView):
    """
    GET /hoteladmin/guest-members/ - List guest members
    POST /hoteladmin/guest-members/ - Add a guest member
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            user = request.user
            owner = user if user.role == RoleChoices.HOTELADMIN else getattr(getattr(user, 'staff_profile', None), 'owner', user)

            members = GuestMember.objects.filter(hotel__owner=owner, is_active=True).select_related('guest', 'hotel')

            guest_id = request.query_params.get('guest_id')
            if guest_id:
                members = members.filter(guest_id=guest_id)

            hotel_id = request.query_params.get('hotel_id')
            if hotel_id:
                members = members.filter(hotel_id=hotel_id)

            search = request.query_params.get('search')
            if search:
                members = members.filter(
                    Q(name__icontains=search) |
                    Q(phone__icontains=search) |
                    Q(id_proof_number__icontains=search)
                )

            data = [serialize_guest_member(m) for m in members]
            return Response(
                success_response(data=data, message="Guest members fetched successfully."),
                status=status.HTTP_200_OK
            )
        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    def post(self, request):
        try:
            user = request.user
            owner = user if user.role == RoleChoices.HOTELADMIN else getattr(getattr(user, 'staff_profile', None), 'owner', user)

            validator = validators.GuestMemberCreateValidator(data=request.data)
            if not validator.is_valid():
                raise SerializerError(validator.errors)

            validated_data = validator.validated_data

            try:
                guest = Guest.objects.select_related('hotel').get(
                    id=validated_data["guest_id"],
                    hotel__owner=owner,
                    is_active=True
                )
            except Guest.DoesNotExist:
                return Response(
                    error_response(message="Guest not found", errors="Primary guest does not exist or you do not have permission."),
                    status=status.HTTP_404_NOT_FOUND
                )

            hotel = guest.hotel
            phone = validated_data.get("phone")
            if phone and GuestMember.objects.filter(phone=phone, hotel=hotel, is_active=True).exists():
                return Response(
                    error_response(
                        message="Duplicate member phone",
                        errors=f"A member with phone '{phone}' already exists in this hotel."
                    ),
                    status=status.HTTP_400_BAD_REQUEST
                )

            member = GuestMember(
                guest=guest,
                hotel=hotel,
                name=validated_data["name"],
                age=validated_data.get("age", 0),
                gender=validated_data.get("gender"),
                phone=phone,
                id_proof_type=validated_data.get("id_proof_type", IDProofTypeChoices.AADHAR),
                id_proof_number=validated_data.get("id_proof_number"),
            )

            if "id_proof_image_front" in request.FILES:
                member.id_proof_image_front = request.FILES["id_proof_image_front"]
            if "id_proof_image_back" in request.FILES:
                member.id_proof_image_back = request.FILES["id_proof_image_back"]
            if "guest_image" in request.FILES:
                member.guest_image = request.FILES["guest_image"]

            member.save()

            return Response(
                success_response(
                    message="Guest member added successfully.",
                    data=serialize_guest_member(member)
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


class GuestMemberDetailView(APIView):
    """
    GET, PUT, DELETE /hoteladmin/guest-members/<uuid:member_id>/
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request, member_id):
        try:
            user = request.user
            owner = user if user.role == RoleChoices.HOTELADMIN else getattr(getattr(user, 'staff_profile', None), 'owner', user)

            try:
                member = GuestMember.objects.select_related('guest', 'hotel').get(id=member_id, hotel__owner=owner, is_active=True)
            except GuestMember.DoesNotExist:
                return Response(
                    error_response(message="Member not found", errors="The specified member does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            return Response(
                success_response(data=serialize_guest_member(member), message="Member details fetched successfully."),
                status=status.HTTP_200_OK
            )
        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    def put(self, request, member_id):
        try:
            user = request.user
            owner = user if user.role == RoleChoices.HOTELADMIN else getattr(getattr(user, 'staff_profile', None), 'owner', user)

            try:
                member = GuestMember.objects.select_related('guest', 'hotel').get(id=member_id, hotel__owner=owner, is_active=True)
            except GuestMember.DoesNotExist:
                return Response(
                    error_response(message="Member not found", errors="The specified member does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            validator = validators.GuestMemberUpdateValidator(data=request.data)
            if not validator.is_valid():
                raise SerializerError(validator.errors)

            validated_data = validator.validated_data

            if "phone" in validated_data and validated_data["phone"] != member.phone:
                new_phone = validated_data["phone"]
                if new_phone and GuestMember.objects.filter(phone=new_phone, hotel=member.hotel, is_active=True).exclude(id=member.id).exists():
                    return Response(
                        error_response(
                            message="Duplicate phone",
                            errors=f"Another member with phone '{new_phone}' already exists in this hotel."
                        ),
                        status=status.HTTP_400_BAD_REQUEST
                    )
                member.phone = new_phone

            for field in ["name", "age", "gender", "id_proof_type", "id_proof_number"]:
                if field in validated_data:
                    setattr(member, field, validated_data[field])

            if "id_proof_image_front" in request.FILES:
                member.id_proof_image_front = request.FILES["id_proof_image_front"]
            if "id_proof_image_back" in request.FILES:
                member.id_proof_image_back = request.FILES["id_proof_image_back"]
            if "guest_image" in request.FILES:
                member.guest_image = request.FILES["guest_image"]

            member.save()

            return Response(
                success_response(message="Guest member updated successfully.", data=serialize_guest_member(member)),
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

    def delete(self, request, member_id):
        try:
            user = request.user
            owner = user if user.role == RoleChoices.HOTELADMIN else getattr(getattr(user, 'staff_profile', None), 'owner', user)

            try:
                member = GuestMember.objects.get(id=member_id, hotel__owner=owner, is_active=True)
            except GuestMember.DoesNotExist:
                return Response(
                    error_response(message="Member not found", errors="The specified member does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            member.is_active = False
            member.save(update_fields=['is_active'])

            return Response(
                success_response(message="Guest member deleted successfully."),
                status=status.HTTP_200_OK
            )
        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


# =========================================================================
# STAFF PASSWORD CHANGE VIEW
# =========================================================================

class StaffChangePasswordView(APIView):
    """
    POST /hoteladmin/staff/<uuid:staff_id>/change-password/
    Hotel admin can change a staff member's password.
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request, staff_id):
        try:
            user = request.user
            if user.role != RoleChoices.HOTELADMIN:
                return Response(
                    error_response(message="Permission denied", errors="Only hotel admin can change staff passwords."),
                    status=status.HTTP_403_FORBIDDEN
                )

            try:
                staff_obj = Staff.objects.select_related('Staff_user').get(id=staff_id, owner=user)
            except Staff.DoesNotExist:
                return Response(
                    error_response(message="Staff not found", errors="The specified staff member does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            validator = validators.StaffChangePasswordValidator(data=request.data)
            if not validator.is_valid():
                raise SerializerError(validator.errors)

            new_password = validator.validated_data["password"]
            staff_user = staff_obj.Staff_user
            staff_user.set_password(new_password)
            staff_user.save()

            return Response(
                success_response(message=f"Password for staff '{staff_user.full_name}' changed successfully."),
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


# =========================================================================
# HOTEL ADMIN PROFILE & PASSWORD MANAGEMENT
# =========================================================================

class HotelAdminProfileView(APIView):
    """
    GET, PUT /hoteladmin/profile/
    Hotel Admin view and edit profile details.
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            user = request.user
            plan_name = None
            if user.plan:
                plan_name = user.plan.plan.name if hasattr(user.plan, 'plan') and user.plan.plan else getattr(user.plan, 'name', 'Active Plan')

            return Response(
                success_response(
                    message="Profile details fetched successfully.",
                    data={
                        "id": str(user.id),
                        "full_name": user.full_name,
                        "email": user.email,
                        "mobile": user.mobile,
                        "gender": user.gender,
                        "business_name": user.business_name,
                        "address": user.address,
                        "state": user.state,
                        "pincode": user.pincode,
                        "gst_number": user.gst_number,
                        "role": user.role,
                        "is_active": user.is_active,
                        "plan": {
                            "name": plan_name,
                            "no_of_buildings": user.plan.no_of_buildings if user.plan else 0,
                            "plan_start_date": user.plan_start_date.strftime("%Y-%m-%d") if user.plan_start_date else None,
                            "plan_end_date": user.plan_end_date.strftime("%Y-%m-%d") if user.plan_end_date else None,
                        } if user.plan else None
                    }
                ),
                status=status.HTTP_200_OK
            )
        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    def put(self, request):
        try:
            user = request.user
            validator = validators.HotelAdminProfileUpdateValidator(data=request.data)
            if not validator.is_valid():
                raise SerializerError(validator.errors)

            validated_data = validator.validated_data
            for field in ["full_name", "mobile", "gender", "business_name", "address", "state", "pincode", "gst_number"]:
                if field in validated_data:
                    setattr(user, field, validated_data[field])

            user.save()
            return Response(
                success_response(
                    message="Profile updated successfully.",
                    data={
                        "id": str(user.id),
                        "full_name": user.full_name,
                        "email": user.email,
                        "mobile": user.mobile,
                        "gender": user.gender,
                        "business_name": user.business_name,
                        "address": user.address,
                        "state": user.state,
                        "pincode": user.pincode,
                        "gst_number": user.gst_number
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


class HotelAdminChangePasswordView(APIView):
    """
    POST /hoteladmin/change-password/
    Change password for logged-in Hotel Admin.
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            user = request.user
            validator = validators.HotelAdminChangePasswordValidator(data=request.data)
            if not validator.is_valid():
                raise SerializerError(validator.errors)

            old_password = validator.validated_data["old_password"]
            new_password = validator.validated_data["new_password"]

            if not user.check_password(old_password):
                return Response(
                    error_response(message="Incorrect password", errors="Current password does not match."),
                    status=status.HTTP_400_BAD_REQUEST
                )

            user.set_password(new_password)
            user.save()

            return Response(
                success_response(message="Password changed successfully."),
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


# =========================================================================
# STAFF PROFILE VIEW (FOR LOGGED-IN STAFF)
# =========================================================================

class StaffProfileView(APIView):
    """
    GET, PUT /hoteladmin/staff/profile/
    Allows logged-in staff member to view and update their own profile.
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            user = request.user
            if user.role != RoleChoices.STAFF:
                return Response(
                    error_response(message="Permission denied", errors="Only staff can access staff profile endpoint."),
                    status=status.HTTP_403_FORBIDDEN
                )

            staff_prof = getattr(user, 'staff_profile', None)
            owner = staff_prof.owner if staff_prof else None
            hotels = Hotel.objects.filter(owner=owner, is_active=True)

            return Response(
                success_response(
                    message="Staff profile fetched successfully.",
                    data={
                        "id": str(user.id),
                        "staff_id": str(staff_prof.id) if staff_prof else None,
                        "full_name": user.full_name,
                        "email": user.email,
                        "mobile": user.mobile,
                        "gender": user.gender,
                        "role": user.role,
                        "designation": staff_prof.designation if staff_prof else "Hotel Staff",
                        "salary": staff_prof.salary if staff_prof else 0,
                        "joined_on": staff_prof.joined_on.strftime("%Y-%m-%d") if staff_prof and staff_prof.joined_on else None,
                        "hotel_admin_name": owner.full_name if owner else "Hotel Administration",
                        "hotel_admin_business": owner.business_name if owner else None,
                        "assigned_hotels": [h.name for h in hotels]
                    }
                ),
                status=status.HTTP_200_OK
            )
        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    def put(self, request):
        try:
            user = request.user
            if user.role != RoleChoices.STAFF:
                return Response(
                    error_response(message="Permission denied", errors="Only staff can update staff profile."),
                    status=status.HTTP_403_FORBIDDEN
                )

            validator = validators.StaffProfileUpdateValidator(data=request.data)
            if not validator.is_valid():
                raise SerializerError(validator.errors)

            validated_data = validator.validated_data
            if "full_name" in validated_data:
                user.full_name = validated_data["full_name"]
            if "mobile" in validated_data:
                user.mobile = validated_data["mobile"]
            if "gender" in validated_data:
                user.gender = validated_data["gender"]
            user.save()

            return Response(
                success_response(
                    message="Staff profile updated successfully.",
                    data={
                        "id": str(user.id),
                        "full_name": user.full_name,
                        "email": user.email,
                        "mobile": user.mobile,
                        "gender": user.gender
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


# =========================================================================
# ROOM BOOKING SERIALIZER & VIEWS
# =========================================================================

def serialize_booking(b):
    return {
        "id": str(b.id),
        "custom_booking_code": b.custom_booking_code or f"BK-{str(b.id)[:8].upper()}",
        "hotel_id": str(b.hotel.id) if b.hotel else None,
        "hotel_name": b.hotel.name if b.hotel else "N/A",
        "guest": {
            "id": str(b.guest.id),
            "name": b.guest.name,
            "phone": b.guest.phone,
            "email": b.guest.email,
            "id_proof_type": b.guest.get_id_proof_type_display(),
            "id_proof_number": b.guest.id_proof_number
        } if b.guest else None,
        "rooms": [
            {
                "id": str(r.id),
                "room_number": r.room_number,
                "floor_number": r.floor.floor_number if r.floor else None,
                "price": r.price,
                "status": r.status,
                "is_ac": r.is_ac
            }
            for r in b.room.all()
        ],
        "guest_members": [
            {
                "id": str(m.id),
                "name": m.name,
                "age": m.age,
                "gender": m.gender,
                "phone": m.phone
            }
            for m in b.guest_members.all()
        ],
        "check_in": b.check_in.strftime("%Y-%m-%d"),
        "check_out": b.check_out.strftime("%Y-%m-%d"),
        "check_in_time": b.check_in_time.strftime("%H:%M") if b.check_in_time else "12:00",
        "check_out_time": b.check_out_time.strftime("%H:%M") if b.check_out_time else "11:00",
        "status": b.status,
        "status_label": b.get_status_display(),
        "booking_type": b.booking_type,
        "total_price": float(b.total_price),
        "advance_amount": float(b.advance_amount),
        "balance_amount": max(float(b.total_price) - float(b.advance_amount), 0),
        "discount_price": b.discount_price,
        "before_discount": b.before_discount,
        "gst_amount": float(b.gst_amount or 0),
        "final_price": float(b.total_price) + float(b.gst_amount or 0),
        "duration_in_days": b.duration_in_days,
        "no_of_guests": b.no_of_guests,
        "special_requests": b.special_requests,
        "booking_date": b.booking_date.strftime("%Y-%m-%d %H:%M") if b.booking_date else None,
        "created_at": b.created_at.strftime("%Y-%m-%d %H:%M"),
        "room_change_history": [
            {
                "id": str(log.id),
                "old_room_number": log.old_room.room_number if log.old_room else "N/A",
                "new_room_number": log.new_room.room_number if log.new_room else "N/A",
                "reason": log.reason,
                "old_room_price": float(log.old_room_price),
                "new_room_price": float(log.new_room_price),
                "price_difference": float(log.price_difference),
                "changed_by": log.changed_by.full_name if log.changed_by else "Staff/Admin",
                "changed_at": log.changed_at.strftime("%Y-%m-%d %H:%M")
            }
            for log in b.room_changes.all()
        ]
    }


class AvailableRoomsForBookingView(APIView):
    """
    GET /hoteladmin/rooms/available/
    Returns rooms that are VACANT and NOT BOOKED for the given date range [from_date, to_date].
    Query Params:
      - hotel_id: UUID (required)
      - from_date: YYYY-MM-DD (required)
      - to_date: YYYY-MM-DD (required)
      - floor_id: UUID (optional)
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            user = request.user
            owner = user if user.role == RoleChoices.HOTELADMIN else getattr(getattr(user, 'staff_profile', None), 'owner', user)

            hotel_id = request.query_params.get("hotel_id")
            if not hotel_id:
                return Response(
                    error_response(message="Hotel ID is required", errors="hotel_id query parameter is required."),
                    status=status.HTTP_400_BAD_REQUEST
                )

            try:
                hotel = Hotel.objects.get(id=hotel_id, owner=owner, is_active=True)
            except Hotel.DoesNotExist:
                return Response(
                    error_response(message="Hotel not found", errors="You do not have access to this hotel."),
                    status=status.HTTP_404_NOT_FOUND
                )

            from_date_str = request.query_params.get("from_date")
            to_date_str = request.query_params.get("to_date")

            if not from_date_str or not to_date_str:
                return Response(
                    error_response(message="Date range required", errors="Both from_date and to_date (YYYY-MM-DD) are required."),
                    status=status.HTTP_400_BAD_REQUEST
                )

            try:
                from_date = datetime.strptime(from_date_str, "%Y-%m-%d").date()
                to_date = datetime.strptime(to_date_str, "%Y-%m-%d").date()
            except ValueError:
                return Response(
                    error_response(message="Invalid date format", errors="Use YYYY-MM-DD format for from_date and to_date."),
                    status=status.HTTP_400_BAD_REQUEST
                )

            if to_date < from_date:
                return Response(
                    error_response(message="Invalid range", errors="to_date cannot be earlier than from_date."),
                    status=status.HTTP_400_BAD_REQUEST
                )

            rooms_qs = Room.objects.filter(
                floor__hotel=hotel,
                is_active=True
            ).exclude(status=RoomStatusChoices.MAINTENANCE).select_related('floor', 'room_type')

            floor_id = request.query_params.get("floor_id")
            if floor_id:
                rooms_qs = rooms_qs.filter(floor_id=floor_id)

            # Find active bookings that overlap with requested range
            overlapping_bookings = Booking.objects.filter(
                hotel=hotel,
                status__in=[BookingStatusChoices.CHECKED_IN, BookingStatusChoices.PENDING],
                check_in__lt=to_date,
                check_out__gt=from_date
            )
            booked_room_ids = overlapping_bookings.values_list('room__id', flat=True)

            available_rooms = rooms_qs.exclude(id__in=booked_room_ids)

            data = [
                {
                    "id": str(r.id),
                    "room_number": r.room_number,
                    "floor_id": str(r.floor.id),
                    "floor_number": r.floor.floor_number,
                    "room_type": r.room_type.name if r.room_type else "Standard",
                    "price": r.price,
                    "is_ac": r.is_ac,
                    "status": r.status
                }
                for r in available_rooms
            ]

            return Response(
                success_response(
                    message=f"Found {len(data)} available rooms for selected dates.",
                    data={
                        "from_date": from_date_str,
                        "to_date": to_date_str,
                        "total_available": len(data),
                        "rooms": data
                    }
                ),
                status=status.HTTP_200_OK
            )
        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class BookingListCreateView(APIView):
    """
    GET, POST /hoteladmin/bookings/
    Staff & Hotel Admin can view and create room bookings.
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            user = request.user
            owner = user if user.role == RoleChoices.HOTELADMIN else getattr(getattr(user, 'staff_profile', None), 'owner', user)

            bookings_qs = Booking.objects.filter(hotel__owner=owner).select_related('guest', 'hotel').prefetch_related('room', 'room__floor', 'guest_members').order_by('-created_at')

            hotel_id = request.query_params.get("hotel_id")
            if hotel_id:
                bookings_qs = bookings_qs.filter(hotel_id=hotel_id)

            status_filter = request.query_params.get("status")
            if status_filter:
                bookings_qs = bookings_qs.filter(status=status_filter)

            search = request.query_params.get("search", "").strip()
            if search:
                bookings_qs = bookings_qs.filter(
                    Q(guest__name__icontains=search) |
                    Q(guest__phone__icontains=search) |
                    Q(custom_booking_code__icontains=search) |
                    Q(room__room_number__icontains=search)
                ).distinct()

            start_date = request.query_params.get("start_date")
            end_date = request.query_params.get("end_date")
            if start_date and end_date:
                try:
                    s_d = datetime.strptime(start_date, "%Y-%m-%d").date()
                    e_d = datetime.strptime(end_date, "%Y-%m-%d").date()
                    bookings_qs = bookings_qs.filter(check_in__gte=s_d, check_out__lte=e_d)
                except ValueError:
                    pass

            date_quick = request.query_params.get("date")
            if date_quick:
                today = timezone.now().date()
                if date_quick == "today":
                    bookings_qs = bookings_qs.filter(check_in=today)
                elif date_quick == "tomorrow":
                    bookings_qs = bookings_qs.filter(check_in=today + timedelta(days=1))
                elif date_quick == "thisweek":
                    week_start = today - timedelta(days=today.weekday())
                    week_end = week_start + timedelta(days=6)
                    bookings_qs = bookings_qs.filter(check_in__range=[week_start, week_end])
                elif date_quick == "thismonth":
                    bookings_qs = bookings_qs.filter(check_in__month=today.month, check_in__year=today.year)

            data = [serialize_booking(b) for b in bookings_qs]
            return Response(
                success_response(message="Bookings fetched successfully.", data=data),
                status=status.HTTP_200_OK
            )
        except Exception as e:
            return Response(
                error_response(message="Failed to fetch bookings", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    def post(self, request):
        try:
            user = request.user
            owner = user if user.role == RoleChoices.HOTELADMIN else getattr(getattr(user, 'staff_profile', None), 'owner', user)

            validator = validators.BookingCreateValidator(data=request.data)
            if not validator.is_valid():
                raise SerializerError(validator.errors)

            validated_data = validator.validated_data
            hotel_id = validated_data["hotel_id"]
            guest_id = validated_data["guest_id"]
            room_ids = validated_data["room_ids"]
            check_in = validated_data["check_in"]
            check_out = validated_data["check_out"]

            if check_out < check_in:
                return Response(
                    error_response(message="Invalid dates", errors="Check-out date cannot be earlier than check-in date."),
                    status=status.HTTP_400_BAD_REQUEST
                )

            try:
                hotel = Hotel.objects.get(id=hotel_id, owner=owner, is_active=True)
            except Hotel.DoesNotExist:
                return Response(
                    error_response(message="Hotel not found", errors="Selected hotel not found or access denied."),
                    status=status.HTTP_404_NOT_FOUND
                )

            try:
                guest = Guest.objects.get(id=guest_id, hotel=hotel, is_active=True)
            except Guest.DoesNotExist:
                return Response(
                    error_response(message="Guest not found", errors="Primary guest not found in this hotel."),
                    status=status.HTTP_404_NOT_FOUND
                )

            # Check room availability
            rooms = list(Room.objects.filter(id__in=room_ids, floor__hotel=hotel, is_active=True))
            if len(rooms) != len(room_ids):
                return Response(
                    error_response(message="Invalid rooms", errors="One or more selected rooms do not belong to this hotel."),
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Check if any room is already booked in overlapping dates
            overlapping = Booking.objects.filter(
                hotel=hotel,
                room__id__in=room_ids,
                status__in=[BookingStatusChoices.CHECKED_IN, BookingStatusChoices.PENDING],
                check_in__lt=check_out,
                check_out__gt=check_in
            )
            if overlapping.exists():
                conflict_rooms = [r.room_number for r in Room.objects.filter(id__in=overlapping.values_list('room__id', flat=True))]
                return Response(
                    error_response(
                        message="Room unavailable",
                        errors=f"Room(s) {', '.join(conflict_rooms)} are already booked for the selected date range."
                    ),
                    status=status.HTTP_400_BAD_REQUEST
                )

            duration = max(1, (check_out - check_in).days)
            code_num = random.randint(1000, 9999)
            code = f"BK-{timezone.now().strftime('%y%m%d')}-{code_num}"
            status_val = validated_data.get("status", BookingStatusChoices.CHECKED_IN)

            with transaction.atomic():
                booking = Booking.objects.create(
                    hotel=hotel,
                    guest=guest,
                    check_in=check_in,
                    check_out=check_out,
                    check_in_time=validated_data.get("check_in_time") or time(12, 0),
                    check_out_time=validated_data.get("check_out_time") or time(11, 0),
                    status=status_val,
                    booking_type=validated_data.get("booking_type", BookingTypeChoices.WALKIN),
                    total_price=validated_data.get("total_price", 0.00),
                    advance_amount=validated_data.get("advance_amount", 0.00),
                    discount_price=validated_data.get("discount_price", 0),
                    before_discount=validated_data.get("before_discount", 0),
                    gst_amount=validated_data.get("gst_amount", 0.00),
                    duration_in_days=duration,
                    no_of_guests=validated_data.get("no_of_guests", 1),
                    special_requests=validated_data.get("special_requests"),
                    custom_booking_code=code,
                )
                booking.room.set(rooms)

                member_ids = validated_data.get("guest_member_ids", [])
                if member_ids:
                    members = GuestMember.objects.filter(id__in=member_ids, guest=guest, is_active=True)
                    booking.guest_members.set(members)

                if status_val == BookingStatusChoices.CHECKED_IN:
                    for r in rooms:
                        r.status = RoomStatusChoices.OCCUPIED
                        r.save(update_fields=['status'])

            # Real-time WebSocket: Broadcast room availability update so browsing guests see rooms taken
            broadcast_room_availability_change(
                hotel_id=hotel.id,
                room_ids=[r.id for r in rooms],
                room_numbers=[r.room_number for r in rooms],
                event="room_booked",
                check_in=check_in,
                check_out=check_out
            )
            if validated_data.get("booking_type") == BookingTypeChoices.ONLINE:
                broadcast_new_online_booking(booking)

            return Response(
                success_response(
                    message=f"Booking {code} confirmed successfully!",
                    data=serialize_booking(booking)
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


class BookingDetailView(APIView):
    """
    GET, PUT, DELETE /hoteladmin/bookings/<uuid:booking_id>/
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request, booking_id):
        try:
            user = request.user
            owner = user if user.role == RoleChoices.HOTELADMIN else getattr(getattr(user, 'staff_profile', None), 'owner', user)

            try:
                b = Booking.objects.select_related('guest', 'hotel').prefetch_related('room', 'room__floor', 'guest_members').get(id=booking_id, hotel__owner=owner)
            except Booking.DoesNotExist:
                return Response(
                    error_response(message="Booking not found", errors="The specified booking does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            return Response(
                success_response(data=serialize_booking(b), message="Booking fetched successfully."),
                status=status.HTTP_200_OK
            )
        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    def put(self, request, booking_id):
        try:
            user = request.user
            owner = user if user.role == RoleChoices.HOTELADMIN else getattr(getattr(user, 'staff_profile', None), 'owner', user)

            try:
                b = Booking.objects.select_related('hotel').prefetch_related('room').get(id=booking_id, hotel__owner=owner)
            except Booking.DoesNotExist:
                return Response(
                    error_response(message="Booking not found", errors="The specified booking does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            validator = validators.BookingUpdateValidator(data=request.data)
            if not validator.is_valid():
                raise SerializerError(validator.errors)

            validated_data = validator.validated_data

            with transaction.atomic():
                if "status" in validated_data:
                    new_status = validated_data["status"]
                    old_status = b.status
                    b.status = new_status

                    if new_status in [BookingStatusChoices.CHECKED_OUT, BookingStatusChoices.CANCELLED]:
                        for r in b.room.all():
                            r.status = RoomStatusChoices.VACANT
                            r.save(update_fields=['status'])
                    elif new_status == BookingStatusChoices.CHECKED_IN and old_status != BookingStatusChoices.CHECKED_IN:
                        for r in b.room.all():
                            r.status = RoomStatusChoices.OCCUPIED
                            r.save(update_fields=['status'])

                if "total_price" in validated_data:
                    b.total_price = validated_data["total_price"]
                if "advance_amount" in validated_data:
                    b.advance_amount = validated_data["advance_amount"]
                if "special_requests" in validated_data:
                    b.special_requests = validated_data["special_requests"]

                b.save()

            # Real-time WebSocket: Broadcast room availability update if status changed
            if "status" in validated_data and b.hotel:
                st = validated_data["status"]
                if st in [BookingStatusChoices.CHECKED_OUT, BookingStatusChoices.CANCELLED]:
                    broadcast_room_availability_change(
                        hotel_id=b.hotel.id,
                        room_ids=[r.id for r in b.room.all()],
                        room_numbers=[r.room_number for r in b.room.all()],
                        event="room_freed"
                    )
                elif st == BookingStatusChoices.CHECKED_IN:
                    broadcast_room_availability_change(
                        hotel_id=b.hotel.id,
                        room_ids=[r.id for r in b.room.all()],
                        room_numbers=[r.room_number for r in b.room.all()],
                        event="room_booked",
                        check_in=b.check_in,
                        check_out=b.check_out
                    )

            return Response(
                success_response(data=serialize_booking(b), message="Booking updated successfully."),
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

    def delete(self, request, booking_id):
        try:
            user = request.user
            owner = user if user.role == RoleChoices.HOTELADMIN else getattr(getattr(user, 'staff_profile', None), 'owner', user)

            try:
                b = Booking.objects.get(id=booking_id, hotel__owner=owner)
            except Booking.DoesNotExist:
                return Response(
                    error_response(message="Booking not found", errors="The specified booking does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            with transaction.atomic():
                for r in b.room.all():
                    r.status = RoomStatusChoices.VACANT
                    r.save(update_fields=['status'])

                b.status = BookingStatusChoices.CANCELLED
                b.save(update_fields=['status'])

            return Response(
                success_response(message="Booking cancelled successfully."),
                status=status.HTTP_200_OK
            )
        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class AvailableRoomsForChangeView(APIView):
    """
    GET /hoteladmin/bookings/<uuid:booking_id>/change-room/available-rooms/?old_room_id=<uuid>
    Lists all valid candidate rooms for changing/shifting a checked-in guest:
    - Same hotel
    - Price >= old room price (no downgrade allowed)
    - Not currently under maintenance
    - No overlapping active bookings from today until booking.check_out
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request, booking_id):
        try:
            user = request.user
            owner = user if user.role == RoleChoices.HOTELADMIN else getattr(getattr(user, 'staff_profile', None), 'owner', user)

            try:
                booking = Booking.objects.select_related('hotel').prefetch_related('room', 'room__floor').get(
                    id=booking_id, hotel__owner=owner
                )
            except Booking.DoesNotExist:
                return Response(
                    error_response(message="Booking not found", errors="The specified booking does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            if booking.status != BookingStatusChoices.CHECKED_IN:
                return Response(
                    error_response(
                        message="Invalid booking status",
                        errors="Room change is only permitted for currently checked-in guests."
                    ),
                    status=status.HTTP_400_BAD_REQUEST
                )

            old_room_id = request.query_params.get("old_room_id")
            if old_room_id:
                try:
                    old_room = booking.room.select_related('floor').get(id=old_room_id)
                except Room.DoesNotExist:
                    return Response(
                        error_response(message="Room not in booking", errors="The specified old room is not part of this booking."),
                        status=status.HTTP_400_BAD_REQUEST
                    )
            else:
                old_room = booking.room.select_related('floor').first()
                if not old_room:
                    return Response(
                        error_response(message="No room found", errors="This booking has no rooms assigned."),
                        status=status.HTTP_400_BAD_REQUEST
                    )

            today = date.today()
            from_date = max(today, booking.check_in)
            to_date = booking.check_out

            if from_date >= to_date:
                to_date = from_date + timedelta(days=1)

            remaining_nights = max(1, (to_date - from_date).days)

            # Overlapping bookings for rooms in this hotel (excluding current booking)
            overlapping_room_ids = Booking.objects.filter(
                hotel=booking.hotel,
                status__in=[BookingStatusChoices.PENDING, BookingStatusChoices.CHECKED_IN],
                check_in__lt=to_date,
                check_out__gt=from_date
            ).exclude(id=booking.id).values_list('room__id', flat=True)

            booked_ids = set(filter(None, overlapping_room_ids))

            # Candidate rooms:
            # 1. Same hotel
            # 2. Exclude old room
            # 3. Exclude rooms under maintenance
            # 4. Exclude rooms with overlapping bookings
            # 5. Price >= old_room.price (no downgrade)
            candidate_rooms = Room.objects.filter(
                floor__hotel=booking.hotel,
                is_active=True,
                price__gte=old_room.price
            ).exclude(
                id=old_room.id
            ).exclude(
                status=RoomStatusChoices.MAINTENANCE
            ).exclude(
                id__in=booked_ids
            ).select_related('floor', 'room_type').order_by('price', 'floor__floor_number', 'room_number')

            data = []
            for r in candidate_rooms:
                daily_diff = float(r.price) - float(old_room.price)
                additional_total = daily_diff * remaining_nights
                data.append({
                    "id": str(r.id),
                    "room_number": r.room_number,
                    "floor_number": r.floor.floor_number if r.floor else None,
                    "room_type": r.room_type.name if r.room_type else ("Deluxe AC" if r.is_ac else "Standard"),
                    "is_ac": r.is_ac,
                    "price": float(r.price),
                    "current_room_price": float(old_room.price),
                    "daily_difference": daily_diff,
                    "remaining_nights": remaining_nights,
                    "additional_amount": additional_total,
                    "status": r.status
                })

            return Response(
                success_response(
                    data={
                        "booking_id": str(booking.id),
                        "custom_booking_code": booking.custom_booking_code,
                        "old_room": {
                            "id": str(old_room.id),
                            "room_number": old_room.room_number,
                            "price": float(old_room.price),
                            "floor_number": old_room.floor.floor_number if old_room.floor else None
                        },
                        "remaining_nights": remaining_nights,
                        "from_date": str(from_date),
                        "check_out_date": str(booking.check_out),
                        "available_rooms": data
                    },
                    message="Available rooms for change fetched successfully."
                ),
                status=status.HTTP_200_OK
            )

        except Exception as e:
            return Response(
                error_response(message="Something went wrong", errors=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class BookingChangeRoomView(APIView):
    """
    POST /hoteladmin/bookings/<uuid:booking_id>/change-room/
    Executes the room swap:
    - Validates old room is in booking
    - Validates new room belongs to same hotel, price >= old room, not under maintenance
    - Validates no overlapping bookings for remaining dates
    - Atomic update: old_room -> VACANT, new_room -> OCCUPIED
    - Adjusts booking.total_price if higher price room
    - Creates RoomChangeLog audit entry
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request, booking_id):
        try:
            user = request.user
            owner = user if user.role == RoleChoices.HOTELADMIN else getattr(getattr(user, 'staff_profile', None), 'owner', user)

            try:
                booking = Booking.objects.select_related('hotel').prefetch_related('room', 'room__floor').get(
                    id=booking_id, hotel__owner=owner
                )
            except Booking.DoesNotExist:
                return Response(
                    error_response(message="Booking not found", errors="The specified booking does not exist."),
                    status=status.HTTP_404_NOT_FOUND
                )

            if booking.status != BookingStatusChoices.CHECKED_IN:
                return Response(
                    error_response(
                        message="Action not allowed",
                        errors="Room change can only be performed for currently checked-in guests."
                    ),
                    status=status.HTTP_400_BAD_REQUEST
                )

            validator = validators.RoomChangeValidator(data=request.data)
            if not validator.is_valid():
                raise SerializerError(validator.errors)

            validated_data = validator.validated_data
            old_room_id = validated_data["old_room_id"]
            new_room_id = validated_data["new_room_id"]
            reason = validated_data["reason"]

            try:
                old_room = booking.room.get(id=old_room_id)
            except Room.DoesNotExist:
                return Response(
                    error_response(message="Room mismatch", errors="The old room is not currently assigned to this booking."),
                    status=status.HTTP_400_BAD_REQUEST
                )

            if str(old_room_id) == str(new_room_id):
                return Response(
                    error_response(message="Invalid selection", errors="New room cannot be the same as the current room."),
                    status=status.HTTP_400_BAD_REQUEST
                )

            try:
                new_room = Room.objects.select_related('floor', 'floor__hotel').get(
                    id=new_room_id,
                    floor__hotel=booking.hotel,
                    is_active=True
                )
            except Room.DoesNotExist:
                return Response(
                    error_response(message="New room not found", errors="The selected new room does not belong to this hotel."),
                    status=status.HTTP_404_NOT_FOUND
                )

            if new_room.status == RoomStatusChoices.MAINTENANCE:
                return Response(
                    error_response(message="Room under maintenance", errors="The selected room is currently under maintenance."),
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Price check: same price or high price only, no low price (downgrade)
            if new_room.price < old_room.price:
                return Response(
                    error_response(
                        message="Downgrade not permitted",
                        errors=f"Room change to a lower priced room is not permitted. (Current: ₹{old_room.price}, Selected: ₹{new_room.price})"
                    ),
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Overlap checking for remaining duration
            today = date.today()
            from_date = max(today, booking.check_in)
            to_date = booking.check_out
            if from_date >= to_date:
                to_date = from_date + timedelta(days=1)

            has_conflict = Booking.objects.filter(
                room=new_room,
                status__in=[BookingStatusChoices.PENDING, BookingStatusChoices.CHECKED_IN],
                check_in__lt=to_date,
                check_out__gt=from_date
            ).exclude(id=booking.id).exists()

            if has_conflict:
                return Response(
                    error_response(
                        message="Room overlapping conflict",
                        errors=f"Room {new_room.room_number} is already booked by another reservation within the remaining dates."
                    ),
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Calculate price difference
            remaining_nights = max(1, (to_date - from_date).days)
            daily_diff = new_room.price - old_room.price
            from decimal import Decimal
            additional_amount = Decimal(str(daily_diff)) * Decimal(str(remaining_nights))

            with transaction.atomic():
                # 1. Old room becomes VACANT
                old_room.status = RoomStatusChoices.VACANT
                old_room.save(update_fields=['status'])

                # 2. New room becomes OCCUPIED
                new_room.status = RoomStatusChoices.OCCUPIED
                new_room.save(update_fields=['status'])

                # 3. Swap in booking relation
                booking.room.remove(old_room)
                booking.room.add(new_room)

                # 4. If higher price, update booking total price
                if additional_amount > 0:
                    booking.total_price = Decimal(str(booking.total_price)) + additional_amount
                    booking.save(update_fields=['total_price'])

                # 5. Create RoomChangeLog
                log = RoomChangeLog.objects.create(
                    booking=booking,
                    old_room=old_room,
                    new_room=new_room,
                    changed_by=user,
                    reason=reason,
                    old_room_price=old_room.price,
                    new_room_price=new_room.price,
                    price_difference=additional_amount
                )

            # Real-time WebSocket: Broadcast availability change for shifted rooms
            if booking.hotel:
                broadcast_room_availability_change(
                    hotel_id=booking.hotel.id,
                    room_ids=[old_room.id],
                    room_numbers=[old_room.room_number],
                    event="room_freed"
                )
                broadcast_room_availability_change(
                    hotel_id=booking.hotel.id,
                    room_ids=[new_room.id],
                    room_numbers=[new_room.room_number],
                    event="room_booked",
                    check_in=booking.check_in,
                    check_out=booking.check_out
                )

            return Response(
                success_response(
                    message=f"Room successfully changed from Room {old_room.room_number} to Room {new_room.room_number}.",
                    data={
                        "booking_id": str(booking.id),
                        "old_room_number": old_room.room_number,
                        "new_room_number": new_room.room_number,
                        "old_room_status": old_room.status,
                        "new_room_status": new_room.status,
                        "additional_amount": float(additional_amount),
                        "new_total_price": float(booking.total_price),
                        "new_balance_amount": float(booking.balance_amount),
                        "reason": reason,
                        "changed_at": log.changed_at.strftime("%Y-%m-%d %H:%M")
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



