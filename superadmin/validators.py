from rest_framework import serializers
from authentication.validators import email_validator, validate_password, mobile_validate, gst_validate
from authentication.models import GenderChoices, StatusChoices, PlanDurationChoices
from .models import RoomStatusChoices


class OptionalUUIDField(serializers.UUIDField):
    """
    UUIDField that treats empty string "" or whitespace as None,
    allowing optional UUID fields from forms/APIs to pass without "Must be a valid UUID." error.
    """
    def to_internal_value(self, data):
        if data == "" or data is None or (isinstance(data, str) and not data.strip()):
            return None
        return super().to_internal_value(data)


class HotelAdminCreateValidator(serializers.Serializer):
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
    business_name = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=255)
    gst_number = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=15, validators=[gst_validate])
    address = serializers.CharField(required=False, allow_null=True, allow_blank=True)
    state = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=100)
    pincode = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=15)
    plan_duration_id = OptionalUUIDField(required=False, allow_null=True)
    is_active = serializers.BooleanField(required=False, default=True)


class HotelAdminUpdateValidator(serializers.Serializer):
    full_name = serializers.CharField(required=False, max_length=30, allow_blank=False)
    mobile = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=15)
    gender = serializers.ChoiceField(choices=GenderChoices.choices, required=False)
    business_name = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=255)
    gst_number = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=15, validators=[gst_validate])
    address = serializers.CharField(required=False, allow_null=True, allow_blank=True)
    state = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=100)
    pincode = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=15)
    plan_duration_id = OptionalUUIDField(required=False, allow_null=True)
    is_active = serializers.BooleanField(required=False)


class HotelCreateValidator(serializers.Serializer):
    name = serializers.CharField(
        required=True,
        max_length=255,
        allow_blank=False,
        error_messages={
            'required': 'Hotel name is required.',
            'blank': 'Hotel name cannot be blank.'
        }
    )
    owner_id = OptionalUUIDField(
        required=False,
        allow_null=True,
        error_messages={
            'invalid': 'Invalid owner UUID.'
        }
    )
    no_of_floors = serializers.IntegerField(
        required=True,
        min_value=1,
        error_messages={
            'required': 'Number of floors is required.',
            'min_value': 'Number of floors must be at least 1.',
            'invalid': 'Number of floors must be a valid integer.'
        }
    )
    address = serializers.CharField(
        required=True,
        allow_blank=False,
        error_messages={
            'required': 'Address is required.',
            'blank': 'Address cannot be blank.'
        }
    )
    city = serializers.CharField(
        required=True,
        max_length=100,
        allow_blank=False,
        error_messages={
            'required': 'City is required.',
            'blank': 'City cannot be blank.'
        }
    )
    state = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=100)
    country = serializers.CharField(required=False, default="india", max_length=100)
    pincode = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=20)
    contact_email = serializers.EmailField(required=False, allow_null=True, allow_blank=True)
    contact_phone = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=15)
    manager_id = OptionalUUIDField(required=False, allow_null=True)
    image = serializers.ImageField(required=False, allow_null=True)


class HotelUpdateValidator(serializers.Serializer):
    name = serializers.CharField(required=False, max_length=255, allow_blank=False)
    address = serializers.CharField(required=False, allow_blank=False)
    city = serializers.CharField(required=False, max_length=100, allow_blank=False)
    state = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=100)
    country = serializers.CharField(required=False, max_length=100)
    pincode = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=20)
    contact_email = serializers.EmailField(required=False, allow_null=True, allow_blank=True)
    contact_phone = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=15)
    owner_id = OptionalUUIDField(required=False, allow_null=True)
    is_active = serializers.BooleanField(required=False)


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
    hotel_id = OptionalUUIDField(required=False, allow_null=True)


class RoomTypeCreateValidator(serializers.Serializer):
    name = serializers.CharField(
        required=True,
        max_length=100,
        allow_blank=False,
        error_messages={
            'required': 'Room type name is required.',
            'blank': 'Room type name cannot be blank.'
        }
    )
    is_ac = serializers.BooleanField(required=False, default=False)


class RoomCreateValidator(serializers.Serializer):
    hotel_id = OptionalUUIDField(
        required=False,
        allow_null=True,
        error_messages={
            'invalid': 'Invalid hotel UUID.'
        }
    )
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
    room_type_id = OptionalUUIDField(required=False, allow_null=True)
    is_ac = serializers.BooleanField(required=False, default=False)
    price = serializers.IntegerField(required=False, default=0, min_value=0)
    status = serializers.ChoiceField(
        choices=RoomStatusChoices.choices,
        required=False,
        default=RoomStatusChoices.VACANT
    )


class PlanCreateValidator(serializers.Serializer):
    name = serializers.CharField(
        required=True,
        max_length=50,
        allow_blank=False,
        error_messages={
            'required': 'Plan name is required.',
            'blank': 'Plan name cannot be blank.'
        }
    )
    status = serializers.ChoiceField(
        choices=StatusChoices.choices,
        required=False,
        default=StatusChoices.ACTIVE
    )


class PlanUpdateValidator(serializers.Serializer):
    name = serializers.CharField(required=False, max_length=50, allow_blank=False)
    status = serializers.ChoiceField(choices=StatusChoices.choices, required=False)


class PlanDurationCreateValidator(serializers.Serializer):
    plan_id = serializers.UUIDField(
        required=True,
        error_messages={
            'required': 'Plan ID is required.',
            'invalid': 'Invalid Plan UUID.'
        }
    )
    duration = serializers.ChoiceField(
        choices=PlanDurationChoices.choices,
        required=True,
        error_messages={
            'required': 'Duration is required.',
            'invalid_choice': 'Invalid duration choice.'
        }
    )
    price = serializers.IntegerField(
        required=True,
        min_value=0,
        error_messages={
            'required': 'Price is required.',
            'min_value': 'Price cannot be negative.'
        }
    )
    no_of_buildings = serializers.IntegerField(
        required=True,
        min_value=1,
        error_messages={
            'required': 'Number of buildings is required.',
            'min_value': 'Number of buildings must be at least 1.'
        }
    )
    features = serializers.CharField(required=False, allow_null=True, allow_blank=True)


class PlanDurationUpdateValidator(serializers.Serializer):
    duration = serializers.ChoiceField(choices=PlanDurationChoices.choices, required=False)
    price = serializers.IntegerField(required=False, min_value=0)
    no_of_buildings = serializers.IntegerField(required=False, min_value=1)
    features = serializers.CharField(required=False, allow_null=True, allow_blank=True)


class HotelAssignValidator(serializers.Serializer):
    hotel_admin_id = OptionalUUIDField(
        required=False,
        allow_null=True,
        error_messages={
            'invalid': 'Invalid Hotel Admin UUID.'
        }
    )


class SuperAdminProfileUpdateValidator(serializers.Serializer):
    full_name = serializers.CharField(required=False, max_length=30, allow_blank=False)
    mobile = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=15)
    gender = serializers.ChoiceField(choices=GenderChoices.choices, required=False)
    email = serializers.EmailField(required=False, validators=[email_validator])


class ChangePasswordValidator(serializers.Serializer):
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
    confirm_password = serializers.CharField(
        required=True,
        allow_blank=False,
        error_messages={'required': 'Password confirmation is required.'}
    )

    def validate(self, attrs):
        if attrs.get('new_password') != attrs.get('confirm_password'):
            raise serializers.ValidationError({"confirm_password": "Passwords do not match."})
        return attrs
