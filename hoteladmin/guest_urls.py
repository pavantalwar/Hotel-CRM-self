from django.urls import path
from . import guest_views

urlpatterns = [
    # Auth
    path('register/', guest_views.GuestRegisterView.as_view(), name='guest-register'),
    path('login/', guest_views.GuestLoginView.as_view(), name='guest-login'),
    path('send-otp/', guest_views.GuestSendOtpView.as_view(), name='guest-send-otp'),
    path('profile/', guest_views.GuestProfileView.as_view(), name='guest-profile'),

    # Public Hotel & Room Exploration
    path('hotels/', guest_views.GuestHotelsListView.as_view(), name='guest-hotels-list'),
    path('hotels/<uuid:hotel_id>/', guest_views.GuestHotelDetailView.as_view(), name='guest-hotel-detail'),
    path('rooms/available/', guest_views.GuestAvailableRoomsView.as_view(), name='guest-rooms-available'),

    # Bookings & Payments
    path('bookings/', guest_views.GuestBookingsHistoryView.as_view(), name='guest-bookings-history'),
    path('bookings/create/', guest_views.GuestCreateBookingView.as_view(), name='guest-bookings-create'),
    path('bookings/verify-payment/', guest_views.GuestVerifyRazorpayPaymentView.as_view(), name='guest-bookings-verify-payment'),
    path('bookings/<uuid:booking_id>/', guest_views.GuestBookingDetailView.as_view(), name='guest-booking-detail'),
    path('bookings/<uuid:booking_id>/cancel/', guest_views.GuestCancelBookingView.as_view(), name='guest-booking-cancel'),
    path('payments/', guest_views.GuestPaymentsHistoryView.as_view(), name='guest-payments-history'),
]
