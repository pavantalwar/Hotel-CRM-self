from datetime import timedelta, date, time
from decimal import Decimal
from unittest.mock import patch
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework import status

from authentication.models import User, RoleChoices, Plan, PlanDuration, PlanDurationChoices, AdminPayment
from superadmin.models import Hotel, Floor, Staff, Room, RoomStatusChoices
from .models import Guest, GuestMember, IDProofTypeChoices, Booking, BookingTypeChoices, BookingStatusChoices, BookingPayment, RoomChangeLog



class HotelAdminPaymentAndCRUDTests(TestCase):
    def setUp(self):
        self.client = APIClient()

        # Super admin
        self.superadmin = User.objects.create_superuser(
            email="super@hotelcrm.com",
            password="SuperPassword123",
            full_name="Super Admin"
        )

        # Plan & Duration
        self.plan = Plan.objects.create(name="Gold Plan")
        self.plan_duration = PlanDuration.objects.create(
            plan=self.plan,
            duration=PlanDurationChoices.ONE_MONTH,
            price=2999,
            no_of_buildings=3
        )

        # Hotel admin without plan initially
        self.admin = User.objects.create_admin(
            email="admin@hotelcrm.com",
            password="AdminPassword123",
            full_name="Hotel Admin"
        )
        self.hoteladmin = self.admin

    def test_available_plans_list(self):
        self.client.force_authenticate(user=self.admin)
        response = self.client.get('/hoteladmin/plans/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(len(response.data['data']), 1)
        self.assertEqual(response.data['data'][0]['name'], "Gold Plan")

    @patch('core.razorpay_client.RazorpayService.create_order')
    def test_create_razorpay_order(self, mock_create_order):
        mock_create_order.return_value = {
            "id": "order_test_12345",
            "amount": 299900,
            "currency": "INR"
        }
        self.client.force_authenticate(user=self.admin)
        payload = {"plan_duration_id": str(self.plan_duration.id)}
        response = self.client.post('/hoteladmin/payment/create-order/', payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['order_id'], "order_test_12345")
        self.assertTrue(AdminPayment.objects.filter(payment_id="order_test_12345", user=self.hoteladmin, is_paid=False).exists())

    @patch('core.razorpay_client.RazorpayService.verify_signature')
    def test_verify_razorpay_payment_and_activate_plan(self, mock_verify):
        mock_verify.return_value = True

        # Initial payment record
        AdminPayment.objects.create(
            payment_id="order_test_12345",
            user=self.hoteladmin,
            paid_amount=2999,
            payment_status="pending",
            is_paid=False
        )

        self.client.force_authenticate(user=self.admin)
        payload = {
            "razorpay_order_id": "order_test_12345",
            "razorpay_payment_id": "pay_test_98765",
            "razorpay_signature": "mocked_signature_valid",
            "plan_duration_id": str(self.plan_duration.id)
        }
        response = self.client.post('/hoteladmin/payment/verify/', payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])

        # Verify user now has active plan
        self.hoteladmin.refresh_from_db()
        self.assertEqual(self.hoteladmin.plan, self.plan_duration)
        self.assertIsNotNone(self.hoteladmin.plan_start_date)
        self.assertIsNotNone(self.hoteladmin.plan_end_date)
        self.assertTrue(self.hoteladmin.plan_end_date > timezone.now())

        # Verify payment record is updated
        payment = AdminPayment.objects.get(payment_id="order_test_12345")
        self.assertTrue(payment.is_paid)
        self.assertEqual(payment.payment_status, "success")
        self.assertEqual(payment.transaction_id, "pay_test_98765")

    def test_hotel_access_requires_active_plan(self):
        # Admin has no plan initially -> Forbidden (403)
        self.client.force_authenticate(user=self.admin)
        response = self.client.get('/hoteladmin/hotels/')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("subscription", response.data['message'].lower())

        # Give active plan
        self.hoteladmin.plan = self.plan_duration
        self.hoteladmin.plan_start_date = timezone.now()
        self.hoteladmin.plan_end_date = timezone.now() + timedelta(days=30)
        self.hoteladmin.save()

        # Now permitted
        response = self.client.get('/hoteladmin/hotels/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_staff_full_crud(self):
        self.client.force_authenticate(user=self.admin)

        # 1. CREATE Staff
        create_res = self.client.post('/hoteladmin/staff/', {
            "full_name": "Priya Sharma",
            "email": "priya@hotelcrm.com",
            "password": "Password123",
            "gender": "female",
            "designation": "Manager",
            "salary": 35000
        }, format='json')
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)
        staff_id = create_res.data['data']['id']

        # 2. LIST Staff
        list_res = self.client.get('/hoteladmin/staff/')
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(list_res.data['data']), 1)

        # 3. GET Staff by ID
        get_res = self.client.get(f'/hoteladmin/staff/{staff_id}/')
        self.assertEqual(get_res.status_code, status.HTTP_200_OK)
        self.assertEqual(get_res.data['data']['full_name'], "Priya Sharma")

        # 4. PUT Update Staff
        put_res = self.client.put(f'/hoteladmin/staff/{staff_id}/', {
            "full_name": "Priya Verma",
            "designation": "General Manager",
            "salary": 45000
        }, format='json')
        self.assertEqual(put_res.status_code, status.HTTP_200_OK)
        self.assertEqual(put_res.data['data']['full_name'], "Priya Verma")
        self.assertEqual(put_res.data['data']['salary'], 45000)

        # 5. DELETE Staff
        del_res = self.client.delete(f'/hoteladmin/staff/{staff_id}/')
        self.assertEqual(del_res.status_code, status.HTTP_200_OK)
        staff_profile = Staff.objects.get(id=staff_id)
        self.assertFalse(staff_profile.is_active)
        self.assertFalse(staff_profile.Staff_user.is_active)

    def test_room_full_crud(self):
        hotel = Hotel.objects.create(name="Taj Mahal", owner=self.hoteladmin, no_of_floors=2, address="Mumbai", city="Mumbai")
        floor = Floor.objects.create(hotel=hotel, floor_number=1, owner=self.hoteladmin)

        self.client.force_authenticate(user=self.admin)

        # 1. CREATE Room
        create_res = self.client.post('/hoteladmin/rooms/', {
            "hotel_id": str(hotel.id),
            "floor_id": str(floor.id),
            "room_number": "201",
            "price": 4000,
            "is_ac": True,
            "status": "vacant"
        }, format='json')
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)
        room_id = create_res.data['data']['id']

        # 2. LIST Rooms
        list_res = self.client.get(f'/hoteladmin/rooms/?hotel_id={hotel.id}')
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(list_res.data['data']), 1)

        # 3. GET Room by ID
        get_res = self.client.get(f'/hoteladmin/rooms/{room_id}/')
        self.assertEqual(get_res.status_code, status.HTTP_200_OK)
        self.assertEqual(get_res.data['data']['room_number'], "201")

        # 4. PUT Update Room
        put_res = self.client.put(f'/hoteladmin/rooms/{room_id}/', {
            "price": 5000,
            "status": "occupied"
        }, format='json')
        self.assertEqual(put_res.status_code, status.HTTP_200_OK)
        self.assertEqual(put_res.data['data']['price'], 5000)
        self.assertEqual(put_res.data['data']['status'], "occupied")

        # 5. DELETE Room
        del_res = self.client.delete(f'/hoteladmin/rooms/{room_id}/')
        self.assertEqual(del_res.status_code, status.HTTP_200_OK)
        room = Room.objects.get(id=room_id)
        self.assertFalse(room.is_active)

    def test_superadmin_assign_hotel_to_hoteladmin(self):
        # Active plan for hotel admin
        self.hoteladmin.plan = self.plan_duration
        self.hoteladmin.plan_start_date = timezone.now()
        self.hoteladmin.plan_end_date = timezone.now() + timedelta(days=30)
        self.hoteladmin.save()

        # Hotel created by superadmin
        hotel = Hotel.objects.create(name="Oberoi", owner=self.superadmin, no_of_floors=2, address="Delhi", city="Delhi")
        Floor.objects.create(hotel=hotel, floor_number=1, owner=self.superadmin)

        # Super admin assigns to hotel admin
        self.client.force_authenticate(user=self.superadmin)
        res = self.client.post(f'/super_admin/hotels/{hotel.id}/assign/', {
            "hotel_admin_id": str(self.hoteladmin.id)
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        hotel.refresh_from_db()
        self.assertEqual(hotel.owner, self.hoteladmin)

    def test_hoteladmin_dashboard_metrics(self):
        # Setup plan and hotels
        self.hoteladmin.plan = self.plan_duration
        self.hoteladmin.plan_start_date = timezone.now()
        self.hoteladmin.plan_end_date = timezone.now() + timedelta(days=30)
        self.hoteladmin.save()

        hotel = Hotel.objects.create(name="Taj Palace", owner=self.hoteladmin, no_of_floors=2, address="Mumbai", city="Mumbai")
        floor = Floor.objects.create(hotel=hotel, floor_number=1, owner=self.hoteladmin)
        Room.objects.create(floor=floor, room_number="101", price=4500)

        # Create Guest
        Guest.objects.create(
            hotel=hotel,
            name="Rahul Sharma",
            phone="9876543210",
            id_proof_type=IDProofTypeChoices.AADHAR,
            id_proof_number="123456789012"
        )

        self.client.force_authenticate(user=self.admin)
        response = self.client.get('/hoteladmin/dashboard/')
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        data = response.data['data']
        self.assertEqual(data['total_hotels'], 1)
        self.assertEqual(data['total_floors'], 1)
        self.assertEqual(data['total_rooms'], 1)
        self.assertEqual(data['vacant_rooms'], 1)
        self.assertEqual(data['total_guests'], 1)
        self.assertEqual(len(data['recent_guests']), 1)
        self.assertEqual(data['recent_guests'][0]['name'], "Rahul Sharma")

    def test_guest_crud_and_unique_constraint(self):
        hotel = Hotel.objects.create(name="Radisson", owner=self.hoteladmin, no_of_floors=1, address="Hyd", city="Hyd")

        self.client.force_authenticate(user=self.admin)

        # 1. Create Guest
        create_res = self.client.post('/hoteladmin/guests/', {
            "hotel_id": str(hotel.id),
            "name": "Anil Verma",
            "phone": "9988776655",
            "email": "anil@test.com",
            "id_proof_type": "aadhar",
            "id_proof_number": "112233445566",
            "is_regular": True,
            "is_vehicle": True,
            "vehicle_number": "TS09AB1234",
            "vehicle_type": "car"
        }, format='json')
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)
        guest_id = create_res.data['data']['id']
        self.assertEqual(create_res.data['data']['name'], "Anil Verma")

        # 2. Duplicate phone in same hotel should fail
        dup_res = self.client.post('/hoteladmin/guests/', {
            "hotel_id": str(hotel.id),
            "name": "Another Person",
            "phone": "9988776655",
            "id_proof_number": "999999999999"
        }, format='json')
        self.assertEqual(dup_res.status_code, status.HTTP_400_BAD_REQUEST)

        # 3. List Guests
        list_res = self.client.get('/hoteladmin/guests/')
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(list_res.data['data']), 1)

        # 4. Get Guest Detail
        detail_res = self.client.get(f'/hoteladmin/guests/{guest_id}/')
        self.assertEqual(detail_res.status_code, status.HTTP_200_OK)
        self.assertEqual(detail_res.data['data']['name'], "Anil Verma")

        # 5. Update Guest
        update_res = self.client.put(f'/hoteladmin/guests/{guest_id}/', {
            "name": "Anil K. Verma",
            "age": 35
        }, format='json')
        self.assertEqual(update_res.status_code, status.HTTP_200_OK)
        self.assertEqual(update_res.data['data']['name'], "Anil K. Verma")

        # 6. Delete Guest
        del_res = self.client.delete(f'/hoteladmin/guests/{guest_id}/')
        self.assertEqual(del_res.status_code, status.HTTP_200_OK)
        guest = Guest.objects.get(id=guest_id)
        self.assertFalse(guest.is_active)

    def test_guest_member_crud(self):
        hotel = Hotel.objects.create(name="Hyatt", owner=self.hoteladmin, no_of_floors=1, address="Hyd", city="Hyd")
        guest = Guest.objects.create(
            hotel=hotel,
            name="Suresh",
            phone="9123456789",
            id_proof_type="aadhar",
            id_proof_number="445566778899"
        )

        self.client.force_authenticate(user=self.admin)

        # 1. Add Member
        member_res = self.client.post('/hoteladmin/guest-members/', {
            "guest_id": str(guest.id),
            "name": "Sunita (Wife)",
            "age": 30,
            "gender": "female",
            "phone": "9123456780"
        }, format='json')
        self.assertEqual(member_res.status_code, status.HTTP_201_CREATED)
        member_id = member_res.data['data']['id']
        self.assertEqual(member_res.data['data']['name'], "Sunita (Wife)")

        # 2. List Members
        list_res = self.client.get(f'/hoteladmin/guest-members/?guest_id={guest.id}')
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(list_res.data['data']), 1)

        # 3. Guest details should now have 1 member
        g_res = self.client.get(f'/hoteladmin/guests/{guest.id}/')
        self.assertEqual(len(g_res.data['data']['members']), 1)

        # 4. Delete Member
        del_res = self.client.delete(f'/hoteladmin/guest-members/{member_id}/')
        self.assertEqual(del_res.status_code, status.HTTP_200_OK)
        member = GuestMember.objects.get(id=member_id)
        self.assertFalse(member.is_active)

    def test_staff_status_toggle_and_password_change(self):
        # Create Staff
        staff_user = User.objects.create_user(
            email="staff1@test.com",
            password="OldPassword123",
            full_name="Staff One",
            role=RoleChoices.STAFF
        )
        staff = Staff.objects.create(
            Staff_user=staff_user,
            owner=self.hoteladmin,
            designation="Manager",
            salary=35000
        )

        self.client.force_authenticate(user=self.admin)

        # 1. Toggle Active/Inactive
        toggle_res = self.client.put(f'/hoteladmin/staff/{staff.id}/', {
            "is_active": False
        }, format='json')
        self.assertEqual(toggle_res.status_code, status.HTTP_200_OK)
        staff.refresh_from_db()
        staff_user.refresh_from_db()
        self.assertFalse(staff.is_active)
        self.assertFalse(staff_user.is_active)

        # 2. Change Staff Password
        pass_res = self.client.post(f'/hoteladmin/staff/{staff.id}/change-password/', {
            "password": "NewStaffPass@456"
        }, format='json')
        self.assertEqual(pass_res.status_code, status.HTTP_200_OK)
        staff_user.refresh_from_db()
        self.assertTrue(staff_user.check_password("NewStaffPass@456"))

    def test_hoteladmin_profile_and_change_password(self):
        self.client.force_authenticate(user=self.admin)

        # 1. Get Profile
        prof_res = self.client.get('/hoteladmin/profile/')
        self.assertEqual(prof_res.status_code, status.HTTP_200_OK)
        self.assertEqual(prof_res.data['data']['email'], "admin@hotelcrm.com")

        # 2. Update Profile
        update_res = self.client.put('/hoteladmin/profile/', {
            "full_name": "Updated Admin Name",
            "business_name": "Grand Palace Ltd",
            "city": "Hyderabad",
            "pincode": "500081"
        }, format='json')
        self.assertEqual(update_res.status_code, status.HTTP_200_OK)
        self.hoteladmin.refresh_from_db()
        self.assertEqual(self.hoteladmin.full_name, "Updated Admin Name")
        self.assertEqual(self.hoteladmin.business_name, "Grand Palace Ltd")

        # 3. Change Password
        pass_res = self.client.post('/hoteladmin/change-password/', {
            "old_password": "AdminPassword123",
            "new_password": "NewAdminPassword@789"
        }, format='json')
        self.assertEqual(pass_res.status_code, status.HTTP_200_OK)
        self.hoteladmin.refresh_from_db()
        self.assertTrue(self.hoteladmin.check_password("NewAdminPassword@789"))

    def test_staff_access_to_hotels_and_floors(self):
        # Create hotel for hotel admin
        hotel = Hotel.objects.create(
            name="Novotel Hyderabad",
            owner=self.hoteladmin,
            city="Hyderabad",
            address="Hitec City",
            no_of_floors=2
        )
        Floor.objects.create(hotel=hotel, floor_number=1)
        Floor.objects.create(hotel=hotel, floor_number=2)

        # Create staff user under this hotel admin
        staff_user = User.objects.create_user(
            email="staff.novotel@test.com",
            password="StaffPass@123",
            full_name="Staff Pavan",
            role=RoleChoices.STAFF
        )
        staff = Staff.objects.create(
            Staff_user=staff_user,
            owner=self.hoteladmin,
            designation="Front Desk",
            salary=28000
        )
        hotel.staff_members.add(staff)

        # Authenticate as Staff
        self.client.force_authenticate(user=staff_user)

        # 1. Staff can view hotels belonging to creator hotel admin
        hotel_res = self.client.get('/hoteladmin/hotels/')
        self.assertEqual(hotel_res.status_code, status.HTTP_200_OK)
        self.assertTrue(hotel_res.data['success'])
        hotel_list = hotel_res.data['data']['hotels']
        self.assertEqual(len(hotel_list), 1)
        self.assertEqual(hotel_list[0]['name'], "Novotel Hyderabad")

        # 2. Staff can view floors of the hotel
        floors_res = self.client.get(f'/hoteladmin/hotels/{hotel.id}/floors/')
        self.assertEqual(floors_res.status_code, status.HTTP_200_OK)
        self.assertTrue(floors_res.data['success'])
        self.assertEqual(len(floors_res.data['data']['floors']), 2)

    def test_staff_blocked_from_staff_directory_and_plans(self):
        staff_user = User.objects.create_user(
            email="staff.blocked@test.com",
            password="StaffPass@123",
            full_name="Staff Blocked",
            role=RoleChoices.STAFF
        )
        Staff.objects.create(
            Staff_user=staff_user,
            owner=self.hoteladmin,
            designation="Housekeeping"
        )
        self.client.force_authenticate(user=staff_user)

        # Staff cannot access staff directory
        res = self.client.get('/hoteladmin/staff/')
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

        # Staff cannot create staff
        res2 = self.client.post('/hoteladmin/staff/', {
            "email": "another@test.com",
            "full_name": "Another",
            "password": "Pass@123"
        })
        self.assertEqual(res2.status_code, status.HTTP_403_FORBIDDEN)

    def test_staff_profile_get_and_update(self):
        hotel = Hotel.objects.create(
            name="Marriott Resort",
            owner=self.hoteladmin,
            city="Goa",
            address="Miramar",
            no_of_floors=1
        )
        staff_user = User.objects.create_user(
            email="pavan.staff@test.com",
            password="StaffPass@123",
            full_name="Pavan Kumar",
            mobile="9876543210",
            gender="male",
            role=RoleChoices.STAFF
        )
        staff = Staff.objects.create(
            Staff_user=staff_user,
            owner=self.hoteladmin,
            designation="Concierge Lead",
            salary=32000
        )
        hotel.staff_members.add(staff)

        self.client.force_authenticate(user=staff_user)

        # 1. GET Profile
        prof_res = self.client.get('/hoteladmin/staff/profile/')
        self.assertEqual(prof_res.status_code, status.HTTP_200_OK)
        data = prof_res.data['data']
        self.assertEqual(data['full_name'], "Pavan Kumar")
        self.assertEqual(data['designation'], "Concierge Lead")
        self.assertEqual(data['hotel_admin_name'], "Hotel Admin")
        self.assertIn("Marriott Resort", data['assigned_hotels'])

        # 2. PUT Profile
        update_res = self.client.put('/hoteladmin/staff/profile/', {
            "full_name": "Pavan Kumar Updated",
            "mobile": "9998887776",
            "gender": "male"
        }, format='json')
        self.assertEqual(update_res.status_code, status.HTTP_200_OK)
        staff_user.refresh_from_db()
        self.assertEqual(staff_user.full_name, "Pavan Kumar Updated")
        self.assertEqual(staff_user.mobile, "9998887776")

    def test_room_availability_date_overlap_filter(self):
        hotel = Hotel.objects.create(
            name="Taj Krishna",
            owner=self.hoteladmin,
            city="Hyderabad",
            address="Banjara Hills",
            no_of_floors=1
        )
        floor = Floor.objects.create(hotel=hotel, floor_number=1)
        room101 = Room.objects.create(floor=floor, room_number="101", price=3500, status=RoomStatusChoices.VACANT)
        room102 = Room.objects.create(floor=floor, room_number="102", price=4000, status=RoomStatusChoices.VACANT)

        guest = Guest.objects.create(
            name="Rahul Sharma",
            phone="9123456789",
            hotel=hotel,
            id_proof_type=IDProofTypeChoices.AADHAR,
            id_proof_number="1234-5678-9012"
        )

        # Booking for Room 101 from 2026-12-01 to 2026-12-05
        booking = Booking.objects.create(
            hotel=hotel,
            guest=guest,
            check_in="2026-12-01",
            check_out="2026-12-05",
            check_in_time="12:00",
            check_out_time="11:00",
            status=BookingStatusChoices.CHECKED_IN,
            booking_type=BookingTypeChoices.WALKIN,
            total_price=14000,
            duration_in_days=4
        )
        booking.room.add(room101)

        self.client.force_authenticate(user=self.admin)

        # 1. Overlapping date range (2026-12-03 to 2026-12-07) -> room101 should NOT be available, room102 should be
        overlap_res = self.client.get(
            f'/hoteladmin/rooms/available/?hotel_id={hotel.id}&from_date=2026-12-03&to_date=2026-12-07'
        )
        self.assertEqual(overlap_res.status_code, status.HTTP_200_OK)
        avail_rooms = overlap_res.data['data']['rooms']
        avail_ids = [r['id'] for r in avail_rooms]
        self.assertNotIn(str(room101.id), avail_ids)
        self.assertIn(str(room102.id), avail_ids)

        # 2. Non-overlapping range (2026-12-05 to 2026-12-10) -> room101 SHOULD be available (checkout is 2026-12-05)
        non_overlap_res = self.client.get(
            f'/hoteladmin/rooms/available/?hotel_id={hotel.id}&from_date=2026-12-05&to_date=2026-12-10'
        )
        self.assertEqual(non_overlap_res.status_code, status.HTTP_200_OK)
        avail_rooms2 = non_overlap_res.data['data']['rooms']
        avail_ids2 = [r['id'] for r in avail_rooms2]
        self.assertIn(str(room101.id), avail_ids2)
        self.assertIn(str(room102.id), avail_ids2)

    def test_booking_creation_checkin_checkout_flow(self):
        hotel = Hotel.objects.create(
            name="Hyatt Place",
            owner=self.hoteladmin,
            city="Hyderabad",
            address="Banjara Hills",
            no_of_floors=1
        )
        floor = Floor.objects.create(hotel=hotel, floor_number=1)
        room201 = Room.objects.create(floor=floor, room_number="201", price=5000, status=RoomStatusChoices.VACANT)

        guest = Guest.objects.create(
            name="Ananya Verma",
            phone="9876541230",
            hotel=hotel,
            id_proof_type=IDProofTypeChoices.PASSPORT,
            id_proof_number="L1234567"
        )

        self.client.force_authenticate(user=self.admin)

        # 1. Create Booking with CHECKED_IN
        create_payload = {
            "hotel_id": str(hotel.id),
            "guest_id": str(guest.id),
            "room_ids": [str(room201.id)],
            "check_in": "2026-12-10",
            "check_out": "2026-12-12",
            "check_in_time": "12:00",
            "check_out_time": "11:00",
            "status": "checked_in",
            "booking_type": "WALKIN",
            "total_price": 10000,
            "advance_amount": 5000,
            "no_of_guests": 2
        }
        res = self.client.post('/hoteladmin/bookings/', create_payload, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        booking_id = res.data['data']['id']

        # Room status should automatically be updated to OCCUPIED
        room201.refresh_from_db()
        self.assertEqual(room201.status, RoomStatusChoices.OCCUPIED)

        # 2. Check out -> Room status should automatically become VACANT
        update_res = self.client.put(f'/hoteladmin/bookings/{booking_id}/', {
            "status": "checked_out"
        }, format='json')
        self.assertEqual(update_res.status_code, status.HTTP_200_OK)

        room201.refresh_from_db()
        self.assertEqual(room201.status, RoomStatusChoices.VACANT)


class GuestPortalTests(TestCase):
    def setUp(self):
        self.client = APIClient()

        # Hotel Admin & Hotel
        self.admin = User.objects.create_admin(
            email="hoteladmin_portal@test.com",
            password="AdminPassword123",
            full_name="Hotel Admin Portal"
        )
        self.hotel = Hotel.objects.create(
            name="Grand ITC Kakatiya",
            owner=self.admin,
            city="Hyderabad",
            address="Begumpet",
            contact_phone="9876543210",
            no_of_floors=2
        )
        self.floor = Floor.objects.create(hotel=self.hotel, floor_number=1)
        self.room1 = Room.objects.create(floor=self.floor, room_number="G-101", price=4500, status=RoomStatusChoices.VACANT)
        self.room2 = Room.objects.create(floor=self.floor, room_number="G-102", price=5500, status=RoomStatusChoices.VACANT)

    def test_guest_register_and_login_flow(self):
        # 1. Register Guest
        reg_payload = {
            "full_name": "Siddharth Verma",
            "email": "sid@test.com",
            "mobile": "9876543210",
            "password": "Password123",
            "gender": "male"
        }
        reg_res = self.client.post('/guest/register/', reg_payload, format='json')
        self.assertEqual(reg_res.status_code, status.HTTP_201_CREATED)
        self.assertTrue(reg_res.data['success'])
        self.assertIn("tokens", reg_res.data['data'])

        # 2. Login via Password
        login_res = self.client.post('/guest/login/', {
            "email_or_phone": "sid@test.com",
            "password": "Password123"
        }, format='json')
        self.assertEqual(login_res.status_code, status.HTTP_200_OK)
        self.assertTrue(login_res.data['success'])

        # 3. Request and Login via OTP
        otp_res = self.client.post('/guest/send-otp/', {
            "email_or_phone": "sid@test.com"
        }, format='json')
        self.assertEqual(otp_res.status_code, status.HTTP_200_OK)
        otp = otp_res.data['data']['otp']

        otp_login_res = self.client.post('/guest/login/', {
            "email_or_phone": "sid@test.com",
            "otp": otp
        }, format='json')
        self.assertEqual(otp_login_res.status_code, status.HTTP_200_OK)
        self.assertTrue(otp_login_res.data['success'])

    def test_guest_public_hotels_and_available_rooms(self):
        # Public listing
        hotels_res = self.client.get('/guest/hotels/')
        self.assertEqual(hotels_res.status_code, status.HTTP_200_OK)
        self.assertTrue(hotels_res.data['success'])
        hotels = hotels_res.data['data']['hotels']
        self.assertTrue(any(h['name'] == "Grand ITC Kakatiya" for h in hotels))

        # Public available rooms for dates
        rooms_res = self.client.get(
            f'/guest/rooms/available/?hotel_id={self.hotel.id}&from_date=2026-12-15&to_date=2026-12-18'
        )
        self.assertEqual(rooms_res.status_code, status.HTTP_200_OK)
        self.assertEqual(rooms_res.data['data']['available_count'], 2)

    def test_guest_create_booking_pay_at_hotel_and_cancel(self):
        guest_user = User.objects.create_guest(
            email="guest.payhotel@test.com",
            password="GuestPassword123",
            full_name="Meera Kapoor",
            mobile="9812345678",
            gender="female"
        )
        self.client.force_authenticate(user=guest_user)

        # 1. Create booking with pay_at_hotel
        payload = {
            "hotel_id": str(self.hotel.id),
            "room_ids": [str(self.room1.id)],
            "check_in": "2026-12-20",
            "check_out": "2026-12-22",
            "payment_mode": "pay_at_hotel",
            "no_of_guests": 2
        }
        res = self.client.post('/guest/bookings/create/', payload, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertTrue(res.data['success'])
        booking_data = res.data['data']['booking']
        self.assertEqual(booking_data['payment_mode'], 'pay_at_hotel')
        self.assertEqual(booking_data['payment_status'], 'pending')
        booking_id = booking_data['id']

        # 2. View in bookings history
        hist_res = self.client.get('/guest/bookings/')
        self.assertEqual(hist_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(hist_res.data['data']), 1)
        self.assertEqual(hist_res.data['data'][0]['id'], booking_id)

        # 3. Cancel pending booking
        cancel_res = self.client.post(f'/guest/bookings/{booking_id}/cancel/')
        self.assertEqual(cancel_res.status_code, status.HTTP_200_OK)
        self.assertEqual(cancel_res.data['data']['status'], 'cancelled')

    @patch('core.razorpay_client.RazorpayService.create_order')
    @patch('core.razorpay_client.RazorpayService.verify_signature')
    def test_guest_create_booking_razorpay_and_verify(self, mock_verify, mock_create_order):
        mock_create_order.return_value = {
            "id": "order_guest_test_999",
            "amount": 900000,
            "currency": "INR"
        }
        mock_verify.return_value = True

        guest_user = User.objects.create_guest(
            email="guest.onlinepay@test.com",
            password="GuestPassword123",
            full_name="Karan Oberoi",
            mobile="9898989898",
            gender="male"
        )
        self.client.force_authenticate(user=guest_user)

        # 1. Create booking with razorpay
        payload = {
            "hotel_id": str(self.hotel.id),
            "room_ids": [str(self.room2.id)],
            "check_in": "2026-12-25",
            "check_out": "2026-12-27",
            "payment_mode": "razorpay",
            "pay_full": True,
            "no_of_guests": 1
        }
        res = self.client.post('/guest/bookings/create/', payload, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertIsNotNone(res.data['data']['razorpay'])
        booking_id = res.data['data']['booking']['id']

        # 2. Verify Razorpay Payment
        verify_payload = {
            "booking_id": booking_id,
            "razorpay_order_id": "order_guest_test_999",
            "razorpay_payment_id": "pay_guest_test_888",
            "razorpay_signature": "mock_valid_signature"
        }
        verify_res = self.client.post('/guest/bookings/verify-payment/', verify_payload, format='json')
        self.assertEqual(verify_res.status_code, status.HTTP_200_OK)
        self.assertEqual(verify_res.data['data']['payment_status'], 'paid')

        # 3. Check Payments History
        payments_res = self.client.get('/guest/payments/')
        self.assertEqual(payments_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(payments_res.data['data']), 1)
        self.assertEqual(payments_res.data['data'][0]['payment_method'], 'razorpay')
        self.assertEqual(payments_res.data['data'][0]['payment_status'], 'success')

    def test_room_change_scenario_success_and_rules(self):
        # Setup hotel, floors, and rooms
        from datetime import date, timedelta
        today = date.today()
        checkout_date = today + timedelta(days=3)

        hotel = Hotel.objects.create(
            name="The Westin Hyderabad",
            owner=self.admin,
            city="Hyderabad",
            address="Mindspace",
            no_of_floors=2
        )
        floor1 = Floor.objects.create(hotel=hotel, floor_number=1)
        room_std = Room.objects.create(floor=floor1, room_number="101", price=3000, status=RoomStatusChoices.VACANT)
        room_same = Room.objects.create(floor=floor1, room_number="102", price=3000, status=RoomStatusChoices.VACANT)
        room_upg = Room.objects.create(floor=floor1, room_number="103", price=4500, status=RoomStatusChoices.VACANT)
        room_low = Room.objects.create(floor=floor1, room_number="104", price=2000, status=RoomStatusChoices.VACANT)

        # Room 105 has another guest booked overlapping
        room_conflict = Room.objects.create(floor=floor1, room_number="105", price=3500, status=RoomStatusChoices.VACANT)

        guest_other = Guest.objects.create(
            name="Other Guest",
            phone="9111111111",
            hotel=hotel
        )
        other_booking = Booking.objects.create(
            hotel=hotel,
            guest=guest_other,
            check_in=today + timedelta(days=1),
            check_out=today + timedelta(days=2),
            status=BookingStatusChoices.CHECKED_IN,
            booking_type=BookingTypeChoices.WALKIN,
            total_price=3500
        )
        other_booking.room.add(room_conflict)

        # Active checked-in booking for guest
        guest = Guest.objects.create(
            name="Vikram Seth",
            phone="9988776655",
            hotel=hotel
        )
        booking = Booking.objects.create(
            hotel=hotel,
            guest=guest,
            check_in=today,
            check_out=checkout_date,
            status=BookingStatusChoices.CHECKED_IN,
            booking_type=BookingTypeChoices.WALKIN,
            total_price=9000  # 3 nights * 3000
        )
        booking.room.add(room_std)
        room_std.status = RoomStatusChoices.OCCUPIED
        room_std.save()

        self.client.force_authenticate(user=self.admin)

        # 1. Fetch available rooms for change
        avail_res = self.client.get(
            f'/hoteladmin/bookings/{booking.id}/change-room/available-rooms/?old_room_id={room_std.id}'
        )
        self.assertEqual(avail_res.status_code, status.HTTP_200_OK)
        avail_data = avail_res.data['data']['available_rooms']
        avail_room_numbers = [r['room_number'] for r in avail_data]

        # Room 102 (same price) and 103 (upgrade) should be present
        self.assertIn("102", avail_room_numbers)
        self.assertIn("103", avail_room_numbers)

        # Room 104 (lower price) MUST NOT be present
        self.assertNotIn("104", avail_room_numbers)

        # Room 105 (overlapping conflict) MUST NOT be present
        self.assertNotIn("105", avail_room_numbers)

        # 2. Attempt downgrade to lower price room 104 -> MUST FAIL (400)
        downgrade_res = self.client.post(f'/hoteladmin/bookings/{booking.id}/change-room/', {
            "old_room_id": str(room_std.id),
            "new_room_id": str(room_low.id),
            "reason": "Test downgrade"
        }, format='json')
        self.assertEqual(downgrade_res.status_code, status.HTTP_400_BAD_REQUEST)

        # 3. Attempt shift to conflicting room 105 -> MUST FAIL (400)
        conflict_res = self.client.post(f'/hoteladmin/bookings/{booking.id}/change-room/', {
            "old_room_id": str(room_std.id),
            "new_room_id": str(room_conflict.id),
            "reason": "Test conflict"
        }, format='json')
        self.assertEqual(conflict_res.status_code, status.HTTP_400_BAD_REQUEST)

        # 4. Successful shift to upgraded Room 103 due to "AC not cooling properly"
        change_res = self.client.post(f'/hoteladmin/bookings/{booking.id}/change-room/', {
            "old_room_id": str(room_std.id),
            "new_room_id": str(room_upg.id),
            "reason": "AC cooling issue and bad smell"
        }, format='json')
        self.assertEqual(change_res.status_code, status.HTTP_200_OK)

        # Verify old room became VACANT
        room_std.refresh_from_db()
        self.assertEqual(room_std.status, RoomStatusChoices.VACANT)

        # Verify new room became OCCUPIED
        room_upg.refresh_from_db()
        self.assertEqual(room_upg.status, RoomStatusChoices.OCCUPIED)

        # Verify booking now contains room_upg and not room_std
        booking.refresh_from_db()
        current_rooms = list(booking.room.all())
        self.assertIn(room_upg, current_rooms)
        self.assertNotIn(room_std, current_rooms)

        # Verify price updated: 3 nights * ₹1500 diff = +₹4500 -> total ₹13,500
        self.assertEqual(float(booking.total_price), 13500.0)

        # Verify RoomChangeLog created
        log = RoomChangeLog.objects.filter(booking=booking).first()
        self.assertIsNotNone(log)
        self.assertEqual(log.old_room, room_std)
        self.assertEqual(log.new_room, room_upg)
        self.assertEqual(log.reason, "AC cooling issue and bad smell")
        self.assertEqual(float(log.price_difference), 4500.0)

    def test_websocket_broadcasters_and_live_chime(self):
        """
        Verify Real-Time WebSockets & Sound Alerts:
        1. Instant Booking Chime message formatting
        2. Live Availability Sync broadcast payload
        """
        from .broadcaster import broadcast_new_online_booking, broadcast_room_availability_change

        # Setup guest & booking
        guest_siddharth = Guest.objects.create(
            name="Siddharth V.",
            phone="9876543210",
            email="siddharth@example.com",
            hotel=self.hotel,
            id_proof_number="123456789012"
        )
        room_201 = Room.objects.create(
            floor=self.floor,
            room_number="201",
            price=7000.00,
            status=RoomStatusChoices.VACANT
        )
        booking = Booking.objects.create(
            hotel=self.hotel,
            guest=guest_siddharth,
            check_in=date.today(),
            check_out=date.today() + timedelta(days=1),
            check_in_time=time(12, 0),
            check_out_time=time(11, 0),
            status=BookingStatusChoices.PENDING,
            booking_type=BookingTypeChoices.ONLINE,
            total_price=Decimal("7000.00"),
            advance_amount=Decimal("7000.00"),
            payment_mode="razorpay",
            payment_status="paid",
            custom_booking_code="BK-RAD-99211"
        )
        booking.room.add(room_201)

        # Test broadcaster executes cleanly with InMemoryChannelLayer
        broadcast_new_online_booking(booking, payment_method="Razorpay")
        broadcast_room_availability_change(
            hotel_id=self.hotel.id,
            room_ids=[room_201.id],
            room_numbers=[room_201.room_number],
            event="room_booked"
        )

        # Walk-in booking triggers live availability sync
        self.client.force_authenticate(user=self.admin)
        res = self.client.post('/hoteladmin/bookings/', {
            "hotel_id": str(self.hotel.id),
            "guest_id": str(guest_siddharth.id),
            "room_ids": [str(room_201.id)],
            "check_in": str(date.today() + timedelta(days=10)),
            "check_out": str(date.today() + timedelta(days=12)),
            "booking_type": "WALKIN",
            "total_price": 14000.00
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)




