from django.db import models
from django.utils.translation import gettext_lazy as _
import datetime

# local imports
from authentication.models import BaseModel, GenderChoices, User
from superadmin.models import Hotel, Room


class IDProofTypeChoices(models.TextChoices):
    """
    Enum representing types of ID proof used by guests.
    """
    AADHAR = 'aadhar', _('Aadhar Card')
    PASSPORT = 'passport', _('Passport')
    DRIVING_LICENSE = 'driving_license', _('Driving License')
    PAN = 'pan', _("PAN CARD")
    VOTER = 'voter', _("VOTER ID")
    OTHER = 'other', _('Other')


class VehicleTypeChoices(models.TextChoices):
    """
    Enum representing different types of vehicles.
    """
    CAR = 'car', _('Car')
    BIKE = 'bike', _('Bike')
    BUS = 'bus', _('Bus')
    TRUCK = 'truck', _('Truck')
    VAN = 'van', _('Van')
    SCOOTER = 'scooter', _('Scooter')
    OTHER = 'other', _('Other')


class Guest(BaseModel):
    """
    Guest model representing hotel guests.
    """
    name = models.CharField(max_length=100)
    email = models.EmailField(blank=True, null=True)
    phone = models.CharField(max_length=15)
    gender = models.CharField(
        max_length=10,
        choices=GenderChoices.choices,
        null=True,
        blank=True
    )
    id_proof_type = models.CharField(
        max_length=50,
        choices=IDProofTypeChoices.choices,
        default=IDProofTypeChoices.AADHAR
    )
    id_proof_number = models.CharField(max_length=100)
    is_regular = models.BooleanField(default=False)
    id_proof_image_front = models.FileField(upload_to='uploads/', null=True, blank=True)   
    id_proof_image_back = models.FileField(upload_to='uploads/', null=True, blank=True)
    guest_image = models.FileField(upload_to='uploads/', null=True, blank=True)
    is_vehicle = models.BooleanField(default=False, null=True, blank=True)
    vehicle_number = models.CharField(max_length=30, null=True, blank=True, default=None)
    hotel = models.ForeignKey(Hotel, on_delete=models.CASCADE, null=True, blank=True, related_name='guests')
    vehicle_type = models.CharField(
        max_length=20,
        choices=VehicleTypeChoices.choices,
        default="other",
        null=True,
        blank=True
    )
    age = models.PositiveIntegerField(default=0, null=True, blank=True)
    otp_verified = models.BooleanField(default=False)

    class Meta:
        db_table = "guests"
        verbose_name = "Guest"
        verbose_name_plural = "Guests"
        ordering = ['-updated_at']
        constraints = [
            models.UniqueConstraint(fields=['phone', 'hotel'], name='unique_guest_phone_per_hotel')
        ]

    def __str__(self):
        return f"{self.name} - {self.phone}"


class GuestMember(BaseModel):
    """
    GuestMember model representing additional people under a booking/guest.
    """
    guest = models.ForeignKey(Guest, on_delete=models.CASCADE, related_name='members')
    name = models.CharField(max_length=100)
    age = models.PositiveIntegerField(default=0)
    gender = models.CharField(
        max_length=10,
        choices=GenderChoices.choices,
        null=True,
        blank=True
    )
    id_proof_type = models.CharField(
        max_length=50,
        choices=IDProofTypeChoices.choices,
        default=IDProofTypeChoices.AADHAR,
    )
    id_proof_number = models.CharField(max_length=100, null=True, blank=True)
    id_proof_image_front = models.FileField(upload_to='uploads/', null=True, blank=True)   
    id_proof_image_back = models.FileField(upload_to='uploads/', null=True, blank=True)
    guest_image = models.FileField(upload_to='uploads/', null=True, blank=True)
    hotel = models.ForeignKey(Hotel, on_delete=models.CASCADE, null=True, blank=True, related_name='guest_members')
    phone = models.CharField(max_length=15, null=True, blank=True)

    class Meta:
        db_table = 'guest_members'
        verbose_name = "Guest Member"
        verbose_name_plural = "Guest Members"
        ordering = ['guest', 'name']
        constraints = [
            models.UniqueConstraint(fields=['phone', 'hotel'], name='unique_guest_member_phone_per_hotel')
        ]

    def __str__(self):
        return f"{self.name} (Member of {self.guest.name})"


# =========================================================================
# ROOM BOOKINGS MODEL & ENUMS
# =========================================================================

class BookingTypeChoices(models.TextChoices):
    WALKIN = 'WALKIN', _('Walk-in')
    ONLINE = 'ONLINE', _('Online')


class BookingStatusChoices(models.TextChoices):
    """
    Enum representing the status of a booking.
    """
    PENDING = 'pending', _('Pending')
    CHECKED_IN = 'checked_in', _('Checked In')
    CHECKED_OUT = 'checked_out', _('Checked Out')
    CANCELLED = 'cancelled', _('Cancelled')


class Booking(BaseModel):
    guest = models.ForeignKey(Guest, on_delete=models.SET_NULL, related_name='bookings', null=True)
    room = models.ManyToManyField(Room, related_name='bookings_room')
    guest_members = models.ManyToManyField(GuestMember, related_name='guest_member_booking', blank=True)
    check_in = models.DateField()
    check_out = models.DateField()
    check_in_time = models.TimeField(null=True, blank=True, default=datetime.time(12, 0))
    check_out_time = models.TimeField(null=True, blank=True, default=datetime.time(11, 0))
    status = models.CharField(
        max_length=20,
        choices=BookingStatusChoices.choices,
        default=BookingStatusChoices.CHECKED_IN
    )
    booking_type = models.CharField(
        max_length=20,
        choices=BookingTypeChoices.choices,
        default=BookingTypeChoices.WALKIN
    )
    total_price = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    advance_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    special_requests = models.TextField(blank=True, null=True)
    duration_in_days = models.PositiveIntegerField(default=1)
    booking_date = models.DateTimeField(auto_now_add=True)
    no_of_guests = models.PositiveIntegerField(default=1, null=True, blank=True)
    hotel = models.ForeignKey(Hotel, on_delete=models.SET_NULL, null=True, blank=True, related_name='bookings')
    custom_booking_code = models.CharField(max_length=100, blank=True, null=True, unique=True)
    partial_checkout = models.BooleanField(default=None, null=True, blank=True)
    gst_amount = models.DecimalField(
        max_digits=10, decimal_places=2, default=0.00,
        help_text="Calculated GST amount.", null=True, blank=True
    )
    pending_amount = models.DecimalField(default=0, null=True, blank=True, max_digits=65, decimal_places=5)
    partial_checkout_rooms = models.ManyToManyField(Room, related_name='partial_bookings_room', blank=True)
    refund_amount = models.DecimalField(
        max_digits=10, decimal_places=2, default=0.00,
        null=True, blank=True, help_text="Total amount refunded on partial checkout" 
    )
    room_chekout_info = models.JSONField(default=list, null=True, blank=True)
    discount_price = models.PositiveIntegerField(default=0)
    before_discount = models.PositiveIntegerField(default=0)
    booked_by_user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='guest_portal_bookings')
    payment_mode = models.CharField(max_length=30, default='pay_at_hotel')
    payment_status = models.CharField(max_length=30, default='pending')
    razorpay_order_id = models.CharField(max_length=100, null=True, blank=True)
    razorpay_payment_id = models.CharField(max_length=100, null=True, blank=True)
    razorpay_signature = models.CharField(max_length=255, null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        db_table = 'room_bookings'
        verbose_name = 'Booking'
        verbose_name_plural = 'Bookings'

    def __str__(self):
        return f"Booking {self.custom_booking_code or self.id} by {self.guest} - {self.hotel}"

    @property
    def final_price(self):
        return float(self.total_price) + float(self.gst_amount or 0)

    @property
    def balance_amount(self):
        return max(float(self.total_price) - float(self.advance_amount or 0), 0)


class BookingPayment(BaseModel):
    """
    Stores individual payment transactions for a booking.
    """
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name='payments')
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='booking_payments')
    payment_method = models.CharField(max_length=30, default='pay_at_hotel')  # 'razorpay', 'pay_at_hotel', 'cash'
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    payment_status = models.CharField(max_length=30, default='pending')  # 'pending', 'success', 'failed'
    razorpay_order_id = models.CharField(max_length=100, null=True, blank=True)
    razorpay_payment_id = models.CharField(max_length=100, null=True, blank=True)
    razorpay_signature = models.CharField(max_length=255, null=True, blank=True)
    payment_date = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        db_table = 'booking_payments'
        verbose_name = 'Booking Payment'
        verbose_name_plural = 'Booking Payments'

    def __str__(self):
        return f"Payment {self.id} for Booking {self.booking_id} ({self.payment_status})"


class RoomChangeLog(BaseModel):
    """
    Stores an audit log of rooms changed for a checked-in booking.
    Tracks old room, new room, staff/admin who authorized the change, reason, and price adjustment.
    """
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name='room_changes')
    old_room = models.ForeignKey(Room, on_delete=models.SET_NULL, null=True, related_name='old_room_changes')
    new_room = models.ForeignKey(Room, on_delete=models.SET_NULL, null=True, related_name='new_room_changes')
    changed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    reason = models.TextField()
    old_room_price = models.DecimalField(max_digits=10, decimal_places=2)
    new_room_price = models.DecimalField(max_digits=10, decimal_places=2)
    price_difference = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        db_table = 'room_change_logs'
        verbose_name = 'Room Change Log'
        verbose_name_plural = 'Room Change Logs'

    def __str__(self):
        return f"Booking {self.booking.custom_booking_code or self.booking_id}: Room {self.old_room} -> {self.new_room}"

