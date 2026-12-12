from django.urls import path
from . import views

urlpatterns = [
    # Dashboard Cards
    path('dashboard/', views.HotelAdminDashboardView.as_view(), name='hoteladmin-dashboard'),

    # Plans & Razorpay Payments
    path('plans/', views.AvailablePlansView.as_view(), name='hoteladmin-plans'),
    path('payment/create-order/', views.CreateRazorpayOrderView.as_view(), name='hoteladmin-payment-create-order'),
    path('payment/verify/', views.VerifyRazorpayPaymentView.as_view(), name='hoteladmin-payment-verify'),

    # Hotels & Floors
    path('hotels/', views.HotelAdminHotelsView.as_view(), name='hoteladmin-hotels'),
    path('hotels/<uuid:hotel_id>/', views.HotelAdminHotelDetailView.as_view(), name='hoteladmin-hotel-detail'),
    path('hotels/<uuid:hotel_id>/floors/', views.HotelAdminFloorsView.as_view(), name='hoteladmin-hotel-floors'),

    # Staff CRUD & Password
    path('staff/', views.StaffCRUDView.as_view(), name='hoteladmin-staff'),
    path('staff/profile/', views.StaffProfileView.as_view(), name='hoteladmin-staff-profile'),
    path('staff/<uuid:staff_id>/', views.StaffCRUDView.as_view(), name='hoteladmin-staff-detail'),
    path('staff/<uuid:staff_id>/change-password/', views.StaffChangePasswordView.as_view(), name='hoteladmin-staff-change-password'),

    # Room CRUD & Availability (POST create, GET list, GET id, PUT update, DELETE)
    path('rooms/', views.RoomCRUDView.as_view(), name='hoteladmin-rooms'),
    path('rooms/available/', views.AvailableRoomsForBookingView.as_view(), name='hoteladmin-rooms-available'),
    path('rooms/<uuid:room_id>/', views.RoomCRUDView.as_view(), name='hoteladmin-room-detail'),

    # Room Bookings
    path('bookings/', views.BookingListCreateView.as_view(), name='hoteladmin-bookings'),
    path('bookings/<uuid:booking_id>/', views.BookingDetailView.as_view(), name='hoteladmin-booking-detail'),
    path('bookings/<uuid:booking_id>/change-room/available-rooms/', views.AvailableRoomsForChangeView.as_view(), name='hoteladmin-booking-change-room-available'),
    path('bookings/<uuid:booking_id>/change-room/', views.BookingChangeRoomView.as_view(), name='hoteladmin-booking-change-room'),

    # Guest OTP Verification
    path('guests/generate-otp/', views.GuestGenerateOtpView.as_view(), name='hoteladmin-guests-generate-otp'),
    path('guests/verify-otp/', views.GuestVerifyOtpView.as_view(), name='hoteladmin-guests-verify-otp'),

    # Guest CRUD
    path('guests/', views.GuestListCreateView.as_view(), name='hoteladmin-guests'),
    path('guests/create/', views.GuestListCreateView.as_view(), name='hoteladmin-guests-create'),
    path('guests/<uuid:guest_id>/', views.GuestDetailView.as_view(), name='hoteladmin-guest-detail'),

    # Guest Members CRUD
    path('guest-members/', views.GuestMemberListCreateView.as_view(), name='hoteladmin-guest-members'),
    path('guest-members/<uuid:member_id>/', views.GuestMemberDetailView.as_view(), name='hoteladmin-guest-member-detail'),

    # Hotel Admin Profile & Password Management
    path('profile/', views.HotelAdminProfileView.as_view(), name='hoteladmin-profile'),
    path('change-password/', views.HotelAdminChangePasswordView.as_view(), name='hoteladmin-change-password'),
]

