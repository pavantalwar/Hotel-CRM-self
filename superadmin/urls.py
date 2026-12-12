from django.urls import path
from . import views

urlpatterns = [
    # Dashboard Analytics
    path('dashboard/', views.DashboardStatsView.as_view(), name='superadmin-dashboard'),

    # Hotel Admins CRUD
    path('hotel-admins/', views.HotelAdminListCreateView.as_view(), name='superadmin-hotel-admins'),
    path('hotel-admin/create/', views.HotelAdminListCreateView.as_view(), name='superadmin-hotel-admin-create'),
    path('hotel-admins/<uuid:user_id>/', views.HotelAdminDetailView.as_view(), name='superadmin-hotel-admin-detail'),

    # Hotels CRUD & Linking
    path('hotel/create/', views.HotelCreateView.as_view(), name='superadmin-hotel-create'),
    path('hotels/', views.HotelListView.as_view(), name='superadmin-hotel-list'),
    path('hotels/<uuid:hotel_id>/', views.HotelDetailView.as_view(), name='superadmin-hotel-detail'),
    path('hotels/<uuid:hotel_id>/assign/', views.HotelAssignView.as_view(), name='superadmin-hotel-assign'),
    path('hotels/<uuid:hotel_id>/floors/', views.HotelFloorsListView.as_view(), name='superadmin-hotel-floors'),
    path('hotels/<uuid:hotel_id>/rooms/', views.HotelRoomsListView.as_view(), name='superadmin-hotel-rooms'),
    path('hotels/<uuid:hotel_id>/rooms/create/', views.RoomCreateView.as_view(), name='superadmin-hotel-room-create'),

    # Users View (role filter & search)
    path('users/', views.AllUsersListView.as_view(), name='superadmin-users'),

    # Plans CRUD
    path('plans/', views.PlanView.as_view(), name='superadmin-plans'),
    path('plans/create/', views.PlanView.as_view(), name='superadmin-plan-create'),
    path('plans/<uuid:plan_id>/', views.PlanDetailView.as_view(), name='superadmin-plan-detail'),

    # Plan Durations CRUD
    path('plan-durations/', views.PlanDurationView.as_view(), name='superadmin-plan-durations'),
    path('plan-durations/create/', views.PlanDurationView.as_view(), name='superadmin-plan-duration-create'),
    path('plan-durations/<uuid:duration_id>/', views.PlanDurationDetailView.as_view(), name='superadmin-plan-duration-detail'),

    # Super Admin Profile & Password
    path('profile/', views.SuperAdminProfileView.as_view(), name='superadmin-profile'),
    path('change-password/', views.ChangePasswordView.as_view(), name='superadmin-change-password'),

    # Staff & Rooms
    path('staff/create/', views.StaffCreateView.as_view(), name='superadmin-staff-create'),
    path('room-type/create/', views.RoomTypeCreateView.as_view(), name='superadmin-room-type-create'),
    path('room/create/', views.RoomCreateView.as_view(), name='superadmin-room-create'),
]
