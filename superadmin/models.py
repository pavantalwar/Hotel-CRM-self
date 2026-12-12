from django.db import models
from django.utils.translation import gettext_lazy as _
from authentication.models import BaseModel, User


class Staff(BaseModel):
    """
    Represents a hotel staff member with extended profile information.
    Each Staff is linked to exactly one User.
    """
    Staff_user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='staff_profile'
    )
    designation = models.CharField(max_length=100, blank=True, null=True)
    joined_on = models.DateField(auto_now_add=True)
    owner = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='owned_staff',
        null=True,
        blank=True
    )
    salary = models.PositiveIntegerField(default=0)

    def __str__(self):
        return f"{self.Staff_user.full_name} - Staff"

    class Meta:
        verbose_name = "Staff"
        verbose_name_plural = "Staff Members"
        db_table = 'staff_profiles'


class Hotel(BaseModel):
    """
    Hotel model representing individual hotel entities.
    """
    name = models.CharField(max_length=255)
    address = models.TextField()
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=100, null=True, blank=True)
    country = models.CharField(max_length=100, default="india", null=True, blank=True)
    pincode = models.CharField(max_length=20, null=True, blank=True)
    no_of_floors = models.IntegerField()
    owner = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        related_name='owned_hotels',
        blank=True,
        null=True
    )
    manager = models.ForeignKey(
        Staff,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='managed_hotels'
    )
    staff_members = models.ManyToManyField(
        Staff,
        blank=True,
        related_name='assigned_hotels'
    )
    image = models.ImageField(upload_to='building_images/', null=True, blank=True)
    contact_email = models.EmailField(null=True, blank=True)
    contact_phone = models.CharField(max_length=15, null=True, blank=True)

    class Meta:
        verbose_name = "Hotel"
        verbose_name_plural = "Hotels"
        ordering = ['-created_at']
        db_table = 'hotels'

    def __str__(self):
        return f"{self.name} ({self.city})"


class Floor(BaseModel):
    """
    Model representing a floor within a hotel.
    """
    hotel = models.ForeignKey(Hotel, on_delete=models.CASCADE, related_name='floors')
    floor_number = models.IntegerField()
    owner = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='owned_floors',
        null=True,
        blank=True
    )
    total_rooms = models.IntegerField(null=True, blank=True)
    wifi_name = models.CharField(null=True, blank=True, max_length=125)
    wifi_password = models.CharField(null=True, blank=True, max_length=125)

    class Meta:
        verbose_name = "Floor"
        verbose_name_plural = "Floors"
        ordering = ['hotel', 'floor_number']
        db_table = 'hotel_floors'
        unique_together = ('hotel', 'floor_number')

    def __str__(self):
        return f"Floor {self.floor_number} - {self.hotel.name}"


class RoomType(BaseModel):
    """
    Room type with AC/Non-AC configuration.
    """
    name = models.CharField(max_length=100)
    is_ac = models.BooleanField(default=False)
    hotel_owner = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='owned_room_types',
        null=True,
        blank=True
    )

    class Meta:
        verbose_name = "Room Type"
        verbose_name_plural = "Room Types"
        db_table = 'room_types'
        unique_together = ('name', 'is_ac', 'hotel_owner')

    def __str__(self):
        return f"{self.name} ({'AC' if self.is_ac else 'Non-AC'})"


class RoomStatusChoices(models.TextChoices):
    VACANT = 'vacant', _('Vacant')
    OCCUPIED = 'occupied', _('Occupied')
    CLEANING = 'cleaning', _('Cleaning')
    MAINTENANCE = 'maintenance', _('Maintenance')
    RESERVED = 'reserved', _('Reserved')


class Room(BaseModel):
    """
    Room model representing individual rooms on a floor.
    """
    floor = models.ForeignKey(
        Floor,
        on_delete=models.SET_NULL,
        related_name='rooms',
        null=True
    )
    room_number = models.CharField(max_length=10)
    room_type = models.ForeignKey(
        RoomType,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='rooms'
    )
    status = models.CharField(
        max_length=20,
        choices=RoomStatusChoices.choices,
        default=RoomStatusChoices.VACANT,
        null=True,
        blank=True
    )
    is_ac = models.BooleanField(default=False)
    price = models.IntegerField(default=0)
    created_by = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='created_rooms',
        blank=True,
        null=True
    )

    class Meta:
        verbose_name = "Room"
        verbose_name_plural = "Rooms"
        ordering = ['floor__floor_number', 'room_number']
        db_table = 'floor_rooms'
        unique_together = ('floor', 'room_number')

    def __str__(self):
        floor_no = self.floor.floor_number if self.floor else 'N/A'
        hotel_name = self.floor.hotel.name if self.floor and self.floor.hotel else 'N/A'
        return f"Room {self.room_number} on Floor {floor_no} hotel {hotel_name}"
