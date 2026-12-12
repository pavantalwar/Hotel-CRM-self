#Django imports
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.utils.translation import gettext_lazy as _
from django.utils import timezone

#external imports
import uuid

#local imports




class BaseModel(models.Model):
    """
    Abstract base model that provides common fields for all models:
    
    Fields:
        id (UUIDField): Unique identifier for each record.
        is_active (BooleanField): Soft-delete or activation flag.
        created_at (DateTimeField): Timestamp when the record was created.
        updated_at (DateTimeField): Timestamp when the record was last updated.
    
    Notes:
        This model is abstract and not created as a standalone database table.
    """
    id = models.UUIDField(unique=True, default=uuid.uuid4, editable=False, primary_key=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True




class StatusChoices(models.TextChoices):
    ACTIVE = 'active', _('Active')
    INACTIVE = 'in_active', _("In Active")

class Plan(BaseModel):
    """
    Represents a base plan configuration shared across different durations.

    Fields:
        - name (CharField): Name of the plan.
        - status (CharField): Active/inactive status of the plan.
    """
    name = models.CharField(max_length=50,unique=True)
    status = models.CharField(
        max_length=20,
        choices=StatusChoices.choices,
        default=StatusChoices.ACTIVE
    )

    def __str__(self):
        return self.name

    class Meta:
        db_table = 'plans'
        verbose_name = "Plan"
        verbose_name_plural = "Plans"
        ordering = ['name']



class PlanDurationChoices(models.TextChoices):
    """
    Enum-like choices for plan durations.
    """
    ONE_MONTH = 'one_month', '1 Month'
    THREE_MONTHS = 'three_months', '3 Months'
    SIX_MONTHS = 'six_months', '6 Months'
    ONE_YEAR = 'one_year', '1 Year'
    FREE_PLAN = 'free_plan', 'Free Plan'
    FIFTEEN_DAYS = 'fifteen_days', 'Fifteen days'

class PlanDuration(BaseModel):
    """
    Stores duration-specific pricing and features for a plan.

    Fields:
        - plan (ForeignKey): Related plan.
        - duration (CharField): Duration type (1 month, 3 months, etc).
        - price (IntegerField): Price for the specified duration.
        - no_of_buildings (IntegerField): Number of buildings allowed.
        - features (TextField): Optional features description.
    """
    plan = models.ForeignKey(
        Plan,
        related_name='durations',
        on_delete=models.CASCADE
    )
    duration = models.CharField(
        max_length=20,
        choices=PlanDurationChoices.choices
    )
    price = models.IntegerField()
    no_of_buildings = models.IntegerField()
    features = models.TextField(null=True, blank=True)

    def __str__(self):
        return f"{self.plan.name} - {self.get_duration_display()}"
    

    
class ContactMessage(BaseModel):
    name = models.CharField(max_length=100)
    email = models.EmailField()
    contact = models.CharField(max_length=12)
    message = models.TextField()


    def __str__(self):
        return f"{self.name} - {self.message}"

class UserManager(BaseUserManager):

    def create_user(self, email, password=None, **extra_fields):

        if not email:
            raise ValueError("Email is required")

        email = self.normalize_email(email)

        extra_fields.setdefault("role", "staff")
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)

        user = self.model(email=email, **extra_fields)

        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()

        user.save(using=self._db)
        return user


    def create_admin(self, email, password=None, **extra_fields):
        """
        Creates a hotel admin.
        """

        extra_fields.setdefault("role", "hotel_admin")
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", False)

        return self.create_user(email, password, **extra_fields)


    def create_guest(self, email, password=None, **extra_fields):
        """
        Creates a guest user.
        """

        extra_fields.setdefault("role", "guest")
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)

        return self.create_user(email, password, **extra_fields)


    def create_superuser(self, email, password=None, **extra_fields):
        """
        Creates a super admin with full permissions.
        """

        extra_fields.setdefault("role", "super_admin")
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)

        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")

        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")

        return self.create_user(email, password, **extra_fields)


class RoleChoices(models.TextChoices):
    SUPERADMIN = 'super_admin',_('Super Admin')
    HOTELADMIN = 'hotel_admin', _('Admin')
    STAFF = 'staff', _('Staff')
    GUEST = "guest", _('Guest')



class GenderChoices(models.TextChoices):
    MALE = 'male', _('Male')
    FEMALE = 'female', _('Female')
    OTHERS = 'others', _('Others')  


class User(AbstractBaseUser):
    """
    Custom User model using email for authentication, supporting roles and additional user attributes.

    Fields:
        id (UUIDField): Primary key and unique identifier.
        role (CharField): Role assigned to the user (admin, manager, staff).
        full_name (CharField): User's full name.
        email (EmailField): Unique email used for login.
        mobile (CharField): Optional unique phone number.
        password (CharField): Hashed password for authentication.
        status (CharField): Indicates if the user is active or inactive.
        gender (CharField): Gender selection.
    
    Authentication:
        USERNAME_FIELD = 'email'
        REQUIRED_FIELDS = ['full_name']
    
    Manager:
        UserManager handles custom user creation (user, manager, superuser).

    Permissions:
        Inherits from PermissionsMixin to support Django's permission system.

    String Representation:
        Returns email and role as string.
    """
    id = models.UUIDField(unique=True, default=uuid.uuid4, editable=False, primary_key=True)
    role = models.CharField(max_length=20, choices=RoleChoices.choices)
    full_name = models.CharField(max_length=30, null=False)
    email = models.EmailField(unique=True, null=True, blank=True)
    mobile = models.CharField(max_length=15, null=True, blank=True, unique=True)
    password = models.CharField(max_length=255, null=True, blank=True)
    status = models.CharField(max_length=20, choices=StatusChoices.choices, default=StatusChoices.ACTIVE)
    gender = models.CharField(max_length=15, choices=GenderChoices.choices, null=False)
    is_staff = models.BooleanField(default=False)
    is_superuser = models.BooleanField(default=False)
    is_active=models.BooleanField(default=True)
    plan = models.ForeignKey(PlanDuration, on_delete=models.SET_NULL, null=True, blank=True)
    plan_start_date = models.DateTimeField(null=True, blank=True)
    plan_end_date = models.DateTimeField(null=True, blank=True)
    business_name = models.CharField(max_length=255,null=True,blank=True)
    gst_number = models.CharField(max_length=15, blank=True, null=True)
    address = models.TextField(null=True,blank=True)
    state = models.CharField(max_length=100,null=True,blank=True)
    pincode = models.CharField(max_length=15, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    signature = models.ImageField(upload_to='signature_images/',null=True,blank=True)


    objects = UserManager()

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['full_name']

    class Meta:
        verbose_name = "User"
        verbose_name_plural = "Users"
        ordering = ['-id']
        db_table = 'users'

    def __str__(self):
        return f"{self.email or 'Unknown'} ({self.role})"
    
    def has_perm(self, perm, obj=None):
        return self.is_superuser

    def has_module_perms(self, app_label):
        return self.is_superuser





class PaymentStatus(models.TextChoices):
        SUCCESS = 'success', _('Success')
        PENDING = 'pending', _('Pending')
        FAILED = 'failed', _('Failed')

class AdminPayment(BaseModel):

    payment_id = models.CharField(null=False, blank=False, max_length=30)
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='admin_payment')
    paid_amount = models.IntegerField(null=False, blank=False)
    payment_status = models.CharField(choices=PaymentStatus.choices, default=PaymentStatus.PENDING, max_length=25)
    payment_mode = models.CharField(null=True, blank=True, max_length=100)
    transaction_id = models.CharField(max_length=50, null=True, blank=True)
    date_of_payment = models.DateTimeField(null=True)
    is_paid = models.BooleanField(default=False)
    upi_id = models.CharField(null=True, blank=True, max_length=40)
    start_date = models.DateTimeField(null=True ,blank= True)
    end_date = models.DateTimeField(null=True ,blank= True)

    class Meta:
        ordering = ['-created_at']
        db_table = 'admin_payments'
        verbose_name_plural = 'Admin Payments' 

    def __str__(self):
        return f'{self.payment_id}'
