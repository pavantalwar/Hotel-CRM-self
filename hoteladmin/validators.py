from rest_framework import serializers
from authentication.models import GenderChoices
from superadmin.models import RoomStatusChoices
from authentication.validators import email_validator, validate_password, mobile_validate
from .models import IDProofTypeChoices, VehicleTypeChoices, BookingTypeChoices, BookingStatusChoices


class OptionalUUIDField(serializers.UUIDField):
    """UUIDField that treats empty string and None as None."""
    def to_internal_value(self, data):
        if data is None or (isinstance(data, str) and data.strip() == ""):
            return None
        return super().to_internal_value(data)



class CreateOrderValidator(serializers.Serializer):
    plan_duration_id = serializers.UUIDField(
        required=True,
        error_messages={
            'required': 'Plan duration ID is required.',
            'invalid': 'Invalid Plan duration UUID.'
        }
    )


class VerifyPaymentValidator(serializers.Serializer):
    razorpay_order_id = serializers.CharField(
        required=True,
        allow_blank=False,
        error_messages={
            'required': 'Razorpay order ID is required.',
            'blank': 'Razorpay order ID cannot be blank.'
        }
    )
    razorpay_payment_id = serializers.CharField(
        required=True,
        allow_blank=False,
        error_messages={
            'required': 'Razorpay payment ID is required.',
            'blank': 'Razorpay payment ID cannot be blank.'
        }
    )
    razorpay_signature = serializers.CharField(
        required=True,
        allow_blank=False,
        error_messages={
            'required': 'Razorpay signature is required.',
            'blank': 'Razorpay signature cannot be blank.'
        }
    )
    plan_duration_id = serializers.UUIDField(
        required=True,
        error_messages={
            'required': 'Plan duration ID is required.',
            'invalid': 'Invalid Plan duration UUID.'
        }
    )


class StaffCreateValidator(serializers.Serializer):
    full_name = serializers.CharField(
        required=True,
        max_length=30,
        allow_blank=False,
        error_messages={
            'required': 'Full Name is required.',
            'blank': 'Full Name cannot be blank.'
        }
    )
    email = serializers.EmailField(
        required=True,
        allow_blank=False,
        validators=[email_validator],
        error_messages={
            'required': 'Email is required.',
            'blank': 'Email cannot be blank.'
        }
    )
    password = serializers.CharField(
        required=True,
        allow_blank=False,
        write_only=True,
        validators=[validate_password],
        error_messages={
            'required': 'Password is required.',
            'blank': 'Password cannot be blank.'
        }
    )
    mobile = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=True,
        max_length=15
    )
    gender = serializers.ChoiceField(
        choices=GenderChoices.choices,
        required=True,
        error_messages={
            'required': 'Gender is required.',
            'invalid_choice': 'Invalid gender choice.'
        }
    )
    designation = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=100)
    salary = serializers.IntegerField(required=False, default=0, min_value=0)
    hotel_id = serializers.UUIDField(required=False, allow_null=True)


class StaffUpdateValidator(serializers.Serializer):
    full_name = serializers.CharField(required=False, max_length=30)
    mobile = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=15)
    gender = serializers.ChoiceField(choices=GenderChoices.choices, required=False)
    designation = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=100)
    salary = serializers.IntegerField(required=False, min_value=0)
    hotel_id = serializers.UUIDField(required=False, allow_null=True)
    is_active = serializers.BooleanField(required=False)


class RoomCreateValidator(serializers.Serializer):
    hotel_id = serializers.UUIDField(required=False, allow_null=True)
    floor_id = serializers.UUIDField(
        required=True,
        error_messages={
            'required': 'Floor ID is required.',
            'invalid': 'Invalid floor UUID.'
        }
    )
    room_number = serializers.CharField(
        required=True,
        max_length=10,
        allow_blank=False,
        error_messages={
            'required': 'Room number is required.',
            'blank': 'Room number cannot be blank.'
        }
    )
    room_type_id = serializers.UUIDField(required=False, allow_null=True)
    is_ac = serializers.BooleanField(required=False, default=False)
    price = serializers.IntegerField(required=False, default=0, min_value=0)
    status = serializers.ChoiceField(
        choices=RoomStatusChoices.choices,
        required=False,
        default=RoomStatusChoices.VACANT
    )


class RoomUpdateValidator(serializers.Serializer):
    room_number = serializers.CharField(required=False, max_length=10)
    room_type_id = serializers.UUIDField(required=False, allow_null=True)
    is_ac = serializers.BooleanField(required=False)
    price = serializers.IntegerField(required=False, min_value=0)
    status = serializers.ChoiceField(choices=RoomStatusChoices.choices, required=False)


# ================= GUEST & GUEST MEMBER VALIDATORS =================

class GuestOTPGenerateValidator(serializers.Serializer):
    mobile = serializers.CharField(
        required=True,
        max_length=15,
        error_messages={'required': 'Mobile number is required.'}
    )
    name = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=100)


class GuestOTPVerifyValidator(serializers.Serializer):
    mobile = serializers.CharField(
        required=True,
        max_length=15,
        error_messages={'required': 'Mobile number is required.'}
    )
    otp = serializers.CharField(
        required=True,
        max_length=10,
        error_messages={'required': 'OTP is required.'}
    )


class GuestCreateValidator(serializers.Serializer):
    hotel_id = OptionalUUIDField(required=False, allow_null=True)
    name = serializers.CharField(
        required=True,
        max_length=100,
        allow_blank=False,
        error_messages={'required': 'Guest name is required.', 'blank': 'Guest name cannot be blank.'}
    )
    email = serializers.EmailField(required=False, allow_null=True, allow_blank=True)
    phone = serializers.CharField(
        required=True,
        max_length=15,
        allow_blank=False,
        error_messages={'required': 'Phone number is required.', 'blank': 'Phone number cannot be blank.'}
    )
    gender = serializers.ChoiceField(choices=GenderChoices.choices, required=False, allow_null=True, allow_blank=True)
    age = serializers.IntegerField(required=False, default=0, min_value=0)
    id_proof_type = serializers.ChoiceField(
        choices=IDProofTypeChoices.choices,
        required=False,
        default=IDProofTypeChoices.AADHAR
    )
    id_proof_number = serializers.CharField(
        required=True,
        max_length=100,
        allow_blank=False,
        error_messages={'required': 'ID Proof number is required.', 'blank': 'ID Proof number cannot be blank.'}
    )
    is_regular = serializers.BooleanField(required=False, default=False)
    is_vehicle = serializers.BooleanField(required=False, default=False)
    vehicle_number = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=30)
    vehicle_type = serializers.ChoiceField(
        choices=VehicleTypeChoices.choices,
        required=False,
        default=VehicleTypeChoices.OTHER,
        allow_null=True,
        allow_blank=True
    )
    otp_verified = serializers.BooleanField(required=False, default=False)
    id_proof_image_front = serializers.FileField(required=False, allow_null=True)
    id_proof_image_back = serializers.FileField(required=False, allow_null=True)
    guest_image = serializers.FileField(required=False, allow_null=True)


class GuestUpdateValidator(serializers.Serializer):
    name = serializers.CharField(required=False, max_length=100)
    email = serializers.EmailField(required=False, allow_null=True, allow_blank=True)
    phone = serializers.CharField(required=False, max_length=15)
    gender = serializers.ChoiceField(choices=GenderChoices.choices, required=False, allow_null=True, allow_blank=True)
    age = serializers.IntegerField(required=False, min_value=0)
    id_proof_type = serializers.ChoiceField(choices=IDProofTypeChoices.choices, required=False)
    id_proof_number = serializers.CharField(required=False, max_length=100)
    is_regular = serializers.BooleanField(required=False)
    is_vehicle = serializers.BooleanField(required=False)
    vehicle_number = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=30)
    vehicle_type = serializers.ChoiceField(choices=VehicleTypeChoices.choices, required=False, allow_null=True, allow_blank=True)
    otp_verified = serializers.BooleanField(required=False)
    hotel_id = OptionalUUIDField(required=False, allow_null=True)
    id_proof_image_front = serializers.FileField(required=False, allow_null=True)
    id_proof_image_back = serializers.FileField(required=False, allow_null=True)
    guest_image = serializers.FileField(required=False, allow_null=True)


class GuestMemberCreateValidator(serializers.Serializer):
    guest_id = serializers.UUIDField(
        required=True,
        error_messages={'required': 'Guest ID is required.', 'invalid': 'Invalid Guest UUID.'}
    )
    hotel_id = OptionalUUIDField(required=False, allow_null=True)
    name = serializers.CharField(
        required=True,
        max_length=100,
        allow_blank=False,
        error_messages={'required': 'Member name is required.', 'blank': 'Member name cannot be blank.'}
    )
    age = serializers.IntegerField(required=False, default=0, min_value=0)
    gender = serializers.ChoiceField(choices=GenderChoices.choices, required=False, allow_null=True, allow_blank=True)
    phone = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=15)
    id_proof_type = serializers.ChoiceField(
        choices=IDProofTypeChoices.choices,
        required=False,
        default=IDProofTypeChoices.AADHAR
    )
    id_proof_number = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=100)
    id_proof_image_front = serializers.FileField(required=False, allow_null=True)
    id_proof_image_back = serializers.FileField(required=False, allow_null=True)
    guest_image = serializers.FileField(required=False, allow_null=True)


class GuestMemberUpdateValidator(serializers.Serializer):
    name = serializers.CharField(required=False, max_length=100)
    age = serializers.IntegerField(required=False, min_value=0)
    gender = serializers.ChoiceField(choices=GenderChoices.choices, required=False, allow_null=True, allow_blank=True)
    phone = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=15)
    id_proof_type = serializers.ChoiceField(choices=IDProofTypeChoices.choices, required=False)
    id_proof_number = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=100)
    id_proof_image_front = serializers.FileField(required=False, allow_null=True)
    id_proof_image_back = serializers.FileField(required=False, allow_null=True)
    guest_image = serializers.FileField(required=False, allow_null=True)


# ================= STAFF & PROFILE MANAGEMENT VALIDATORS =================

class StaffChangePasswordValidator(serializers.Serializer):
    password = serializers.CharField(
        required=True,
        allow_blank=False,
        write_only=True,
        validators=[validate_password],
        error_messages={'required': 'Password is required.', 'blank': 'Password cannot be blank.'}
    )


class HotelAdminProfileUpdateValidator(serializers.Serializer):
    full_name = serializers.CharField(required=False, max_length=100)
    mobile = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=15)
    gender = serializers.ChoiceField(choices=GenderChoices.choices, required=False, allow_null=True, allow_blank=True)
    business_name = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=150)
    address = serializers.CharField(required=False, allow_null=True, allow_blank=True)
    city = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=100)
    state = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=100)
    pincode = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=10)
    gst_number = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=15)


class HotelAdminChangePasswordValidator(serializers.Serializer):
    old_password = serializers.CharField(
        required=True,
        allow_blank=False,
        error_messages={'required': 'Current password is required.'}
    )
    new_password = serializers.CharField(
        required=True,
        allow_blank=False,
        validators=[validate_password],
        error_messages={'required': 'New password is required.'}
    )


class StaffProfileUpdateValidator(serializers.Serializer):
    full_name = serializers.CharField(required=False, max_length=100)
    mobile = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=15)
    gender = serializers.ChoiceField(choices=GenderChoices.choices, required=False, allow_null=True, allow_blank=True)


# ================= ROOM BOOKINGS VALIDATORS =================

class BookingCreateValidator(serializers.Serializer):
    hotel_id = serializers.UUIDField(
        required=True,
        error_messages={'required': 'Hotel ID is required.', 'invalid': 'Invalid Hotel UUID.'}
    )
    guest_id = serializers.UUIDField(
        required=True,
        error_messages={'required': 'Primary guest ID is required.', 'invalid': 'Invalid Guest UUID.'}
    )
    room_ids = serializers.ListField(
        child=serializers.UUIDField(),
        required=True,
        min_length=1,
        error_messages={'required': 'At least one room must be selected.', 'empty': 'At least one room must be selected.'}
    )
    guest_member_ids = serializers.ListField(
        child=serializers.UUIDField(),
        required=False,
        default=list
    )
    check_in = serializers.DateField(
        required=True,
        error_messages={'required': 'Check-in date is required.', 'invalid': 'Invalid check-in date format (YYYY-MM-DD).'}
    )
    check_out = serializers.DateField(
        required=True,
        error_messages={'required': 'Check-out date is required.', 'invalid': 'Invalid check-out date format (YYYY-MM-DD).'}
    )
    check_in_time = serializers.TimeField(required=False, allow_null=True)
    check_out_time = serializers.TimeField(required=False, allow_null=True)
    status = serializers.ChoiceField(
        choices=BookingStatusChoices.choices,
        required=False,
        default=BookingStatusChoices.CHECKED_IN
    )
    booking_type = serializers.ChoiceField(
        choices=BookingTypeChoices.choices,
        required=False,
        default=BookingTypeChoices.WALKIN
    )
    total_price = serializers.DecimalField(max_digits=10, decimal_places=2, required=False, default=0.00)
    advance_amount = serializers.DecimalField(max_digits=10, decimal_places=2, required=False, default=0.00)
    discount_price = serializers.IntegerField(required=False, default=0, min_value=0)
    before_discount = serializers.IntegerField(required=False, default=0, min_value=0)
    gst_amount = serializers.DecimalField(max_digits=10, decimal_places=2, required=False, default=0.00)
    no_of_guests = serializers.IntegerField(required=False, default=1, min_value=1)
    special_requests = serializers.CharField(required=False, allow_null=True, allow_blank=True)


class BookingUpdateValidator(serializers.Serializer):
    status = serializers.ChoiceField(choices=BookingStatusChoices.choices, required=False)
    total_price = serializers.DecimalField(max_digits=10, decimal_places=2, required=False)
    advance_amount = serializers.DecimalField(max_digits=10, decimal_places=2, required=False)
    special_requests = serializers.CharField(required=False, allow_null=True, allow_blank=True)
    check_in = serializers.DateField(required=False)
    check_out = serializers.DateField(required=False)
    room_ids = serializers.ListField(child=serializers.UUIDField(), required=False)


class RoomChangeValidator(serializers.Serializer):
    old_room_id = serializers.UUIDField(
        required=True,
        error_messages={'required': 'Old room ID is required.', 'invalid': 'Invalid Old Room UUID.'}
    )
    new_room_id = serializers.UUIDField(
        required=True,
        error_messages={'required': 'New room ID is required.', 'invalid': 'Invalid New Room UUID.'}
    )
    reason = serializers.CharField(
        required=True,
        allow_blank=False,
        error_messages={'required': 'Reason for room change is required.', 'blank': 'Reason cannot be empty.'}
    )



