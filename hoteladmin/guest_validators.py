from rest_framework import serializers
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _
import re

from authentication.models import GenderChoices
from .models import IDProofTypeChoices


def validate_mobile(mobile):
    if not mobile or str(mobile).strip() == "":
        return
    pattern = r'^[6-9]\d{9}$'
    if not re.match(pattern, str(mobile).strip()):
        raise ValidationError("Mobile number must be a valid 10-digit number.")


def validate_email(email):
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    if not re.match(pattern, str(email).strip()):
        raise ValidationError("Enter a valid email address.")


class GuestRegisterValidator(serializers.Serializer):
    full_name = serializers.CharField(max_length=50, required=True)
    email = serializers.EmailField(required=True, validators=[validate_email])
    mobile = serializers.CharField(max_length=15, required=True, validators=[validate_mobile])
    password = serializers.CharField(min_length=5, required=True, write_only=True)
    gender = serializers.ChoiceField(choices=GenderChoices.choices, default='male')
    id_proof_type = serializers.ChoiceField(
        choices=IDProofTypeChoices.choices,
        default=IDProofTypeChoices.AADHAR,
        required=False
    )
    id_proof_number = serializers.CharField(max_length=100, required=False, allow_blank=True, default='')


class GuestLoginValidator(serializers.Serializer):
    email_or_phone = serializers.CharField(required=True)
    password = serializers.CharField(required=False, allow_blank=True, default=None)
    otp = serializers.CharField(required=False, allow_blank=True, default=None)


class GuestSendOtpValidator(serializers.Serializer):
    email_or_phone = serializers.CharField(required=True)


class GuestMemberItemValidator(serializers.Serializer):
    name = serializers.CharField(max_length=100, required=True)
    age = serializers.IntegerField(default=25, required=False)
    gender = serializers.ChoiceField(choices=GenderChoices.choices, default='male', required=False)
    id_proof_type = serializers.ChoiceField(choices=IDProofTypeChoices.choices, default='aadhar', required=False)
    id_proof_number = serializers.CharField(max_length=100, required=False, allow_blank=True, default='')
    phone = serializers.CharField(max_length=15, required=False, allow_blank=True, default='')


class GuestBookingCreateValidator(serializers.Serializer):
    hotel_id = serializers.UUIDField(required=True)
    room_ids = serializers.ListField(
        child=serializers.UUIDField(),
        min_length=1,
        required=True
    )
    check_in = serializers.DateField(required=True)
    check_out = serializers.DateField(required=True)
    check_in_time = serializers.TimeField(required=False, default="12:00")
    check_out_time = serializers.TimeField(required=False, default="11:00")
    no_of_guests = serializers.IntegerField(required=False, default=1, min_value=1)
    special_requests = serializers.CharField(required=False, allow_blank=True, default='')
    guest_members = serializers.ListField(
        child=GuestMemberItemValidator(),
        required=False,
        default=list
    )
    payment_mode = serializers.ChoiceField(
        choices=['pay_at_hotel', 'razorpay'],
        default='pay_at_hotel'
    )
    pay_full = serializers.BooleanField(required=False, default=False)

    def validate(self, attrs):
        if attrs['check_in'] >= attrs['check_out']:
            raise serializers.ValidationError({"check_out": "Check-out date must be strictly after check-in date."})
        return attrs


class GuestPaymentVerifyValidator(serializers.Serializer):
    booking_id = serializers.UUIDField(required=True)
    razorpay_order_id = serializers.CharField(required=True)
    razorpay_payment_id = serializers.CharField(required=True)
    razorpay_signature = serializers.CharField(required=True)
