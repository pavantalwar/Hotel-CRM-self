
from django.contrib import admin

from .models import Plan, PlanDuration, User


@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'status', 'is_active', 'created_at')
    search_fields = ('name',)
    list_filter = ('status', 'is_active')
    ordering = ('-created_at',)


@admin.register(PlanDuration)
class PlanDurationAdmin(admin.ModelAdmin):
    list_display = ('id', 'plan', 'duration', 'price', 'no_of_buildings', 'is_active', 'created_at')
    search_fields = ('plan__name', 'duration', 'features')
    list_filter = ('duration', 'is_active', 'plan')
    ordering = ('-created_at',)


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ('id', 'full_name', 'email', 'mobile', 'role', 'status', 'is_active', 'created_at')
    search_fields = ('full_name', 'email', 'mobile', 'business_name', 'gst_number')
    list_filter = ('role', 'status', 'gender', 'is_active')
    ordering = ('-created_at',)



