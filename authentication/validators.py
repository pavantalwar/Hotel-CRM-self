
from rest_framework import serializers
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _
from django.core.validators import RegexValidator
import re

from .models import RoleChoices, GenderChoices


def email_validator(value):
    email_pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'

    if not re.match(email_pattern, value):
        raise ValidationError("Enter a valid Email Format.")


def validate_password(password):
    if len(password) < 5:
        raise ValidationError(
            _('Password must be at least 5 characters long.'),
            code='password_length'
        )
    return password


def mobile_validate(mobile):
    if not mobile or str(mobile).strip() == "":
        return
    mobile_number_validator = RegexValidator(
        regex=r'^[6-9]\d{9}$',
        message="Mobile number must be in correct format."
    )

    mobile_number_validator(mobile)


def gst_validate(gst_number):
    if not gst_number or str(gst_number).strip() == "":
        return
    gst_pattern = r'^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$'

    if not re.match(gst_pattern, str(gst_number).strip()):
        raise ValidationError("Enter a valid GST number.")


class UserRegisterValidator(serializers.Serializer):

    full_name = serializers.CharField(required=True,max_length=30,allow_blank=False,error_messages={
            'required': 'Full Name is required.',
            'blank': 'Full Name cannot be blank.',
            'max_length': 'Full Name cannot exceed 30 characters.'
        }
    )

    email = serializers.EmailField(required=True,allow_null=False, allow_blank=False, validators=[email_validator], error_messages={
            'required': 'Email is required.',
            'null': 'Email cannot be null.',
            'blank': 'Email cannot be blank.',
            'invalid': 'Enter a valid email address.'
        }
    )

    password = serializers.CharField(required=True, allow_null=False, allow_blank=False, write_only=True, validators=[validate_password],error_messages={
            'required': 'Password is required.',
            'null': 'Password cannot be null.',
            'blank': 'Password cannot be empty.'
        }
    )

    mobile = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=15, error_messages={
            'max_length': 'Mobile number cannot exceed 15 characters.'
        }
    )

    role = serializers.ChoiceField(choices=RoleChoices.choices, required=True, error_messages={
            'required': 'User role is required.',
            'invalid_choice': 'Invalid user role.'
        }
    )

    gender = serializers.ChoiceField(choices=GenderChoices.choices, required=True, allow_null=False,error_messages={
            'required': 'Gender is required.',
            'null': 'Gender cannot be null.',
            'invalid_choice': 'Invalid gender choice.'
        }
    )

    business_name = serializers.CharField(required=False, allow_null=True,allow_blank=True,max_length=255)

    gst_number = serializers.CharField(required=False,allow_null=True, allow_blank=True, max_length=15, validators=[gst_validate])

    address = serializers.CharField(required=False,allow_null=True,allow_blank=True)

    state = serializers.CharField(required=False,allow_null=True,allow_blank=True, max_length=100)

    pincode = serializers.CharField(required=False,allow_null=True,allow_blank=True,max_length=15)

    signature = serializers.ImageField(required=False, allow_null=True)


class UserUpdateValidator(serializers.Serializer):
    full_name = serializers.CharField(required=False, max_length=30)
    email = serializers.EmailField(required=False, validators=[email_validator])
    mobile = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=15)
    gender = serializers.ChoiceField(choices=GenderChoices.choices, required=False)


class LoginValidator(serializers.Serializer):
    email = serializers.EmailField(
        required=True,
        allow_blank=False,
        error_messages={
            'required': 'Email is required.',
            'blank': 'Email cannot be blank.',
            'invalid': 'Enter a valid email address.'
        },
        validators=[email_validator]
    )
    role = serializers.ChoiceField(
        choices=RoleChoices.choices,
        required=True,
        allow_null=False,
        error_messages={
            'required': 'User Role is required.',
            'invalid_choice': 'Invalid User Role choice value.'
        }
    )
    password = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=True,
        error_messages={
            'blank': 'Password field cannot be empty.'
        }
    )
    otp = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=True,
        max_length=6,
        min_length=6,
        error_messages={
            'max_length': 'OTP must be 6 digits.',
            'min_length': 'OTP must be 6 digits.'
        }
    )
    send_otp = serializers.BooleanField(
        required=False,
        default=False
    )

    def validate(self, attrs):
        send_otp = attrs.get('send_otp', False)
        password = attrs.get('password')
        otp = attrs.get('otp')

        if not send_otp and not password and not otp:
            raise ValidationError(
                'Please provide password, otp, or set send_otp=True to request an OTP.'
            )
        return attrs
