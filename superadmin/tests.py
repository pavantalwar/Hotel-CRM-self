from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework import status
from authentication.models import User, RoleChoices, Plan, PlanDuration, PlanDurationChoices
from superadmin.models import Hotel, Floor, Staff, RoomType, Room, RoomStatusChoices


class SuperAdminAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()

        # Super admin user
        self.superadmin = User.objects.create_superuser(
            email="superadmin@hotelcrm.com",
            password="SuperPassword123",
            full_name="Super Administrator"
        )

        # Plan for hotel admin (allowing 2 buildings)
        self.plan = Plan.objects.create(name="Standard Plan")
        self.plan_duration = PlanDuration.objects.create(
            plan=self.plan,
            duration=PlanDurationChoices.ONE_MONTH,
            price=1000,
            no_of_buildings=2
        )

        # Hotel admin user
        self.hoteladmin = User.objects.create_admin(
            email="hoteladmin@hotelcrm.com",
            password="AdminPassword123",
            full_name="Hotel Admin One",
            plan=self.plan_duration
        )

    def test_create_hotel_admin_by_superadmin(self):
        self.client.force_authenticate(user=self.superadmin)
        payload = {
            "full_name": "New Hotel Admin",
            "email": "newadmin@hotelcrm.com",
            "password": "Password123",
            "gender": "male",
            "mobile": "9876543210",
            "business_name": "Grand Palace Group"
        }
        response = self.client.post('/super_admin/hotel-admin/create/', payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(response.data['success'])
        self.assertTrue(User.objects.filter(email="newadmin@hotelcrm.com", role=RoleChoices.HOTELADMIN).exists())

    def test_create_hotel_admin_forbidden_for_non_superadmin(self):
        self.client.force_authenticate(user=self.hoteladmin)
        payload = {
            "full_name": "Unauthorized Admin",
            "email": "unauth@hotelcrm.com",
            "password": "Password123",
            "gender": "male"
        }
        response = self.client.post('/super_admin/hotel-admin/create/', payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_create_hotel_and_auto_generate_floors(self):
        self.client.force_authenticate(user=self.superadmin)
        payload = {
            "name": "Grand Hotel",
            "owner_id": str(self.hoteladmin.id),
            "no_of_floors": 3,
            "address": "123 Main Street",
            "city": "Mumbai",
            "state": "Maharashtra",
            "country": "India",
            "pincode": "400001",
            "contact_email": "grandhotel@gmail.com",
            "contact_phone": "9876543210"
        }
        response = self.client.post('/super_admin/hotel/create/', payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(response.data['success'])

        hotel_id = response.data['data']['id']
        hotel = Hotel.objects.get(id=hotel_id)
        self.assertEqual(hotel.floors.count(), 3)
        self.assertEqual(list(hotel.floors.values_list('floor_number', flat=True)), [1, 2, 3])

    def test_create_hotel_without_owner(self):
        self.client.force_authenticate(user=self.superadmin)
        payload = {
            "name": "Radison Hotel",
            "owner_id": "",
            "no_of_floors": 2,
            "address": "Gachibowli",
            "city": "Hyderabad",
            "contact_email": "radison@gmail.com",
            "contact_phone": "9440013974"
        }
        response = self.client.post('/super_admin/hotel/create/', payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(response.data['success'])
        hotel = Hotel.objects.get(id=response.data['data']['id'])
        self.assertIsNone(hotel.owner)
        self.assertEqual(hotel.floors.count(), 2)

    def test_create_hotel_plan_limit_exceeded(self):
        self.client.force_authenticate(user=self.superadmin)
        # Create 2 hotels (limit is 2)
        Hotel.objects.create(name="H1", owner=self.hoteladmin, no_of_floors=1, address="A1", city="C1")
        Hotel.objects.create(name="H2", owner=self.hoteladmin, no_of_floors=1, address="A2", city="C2")

        payload = {
            "name": "H3",
            "owner_id": str(self.hoteladmin.id),
            "no_of_floors": 2,
            "address": "A3",
            "city": "C3"
        }
        response = self.client.post('/super_admin/hotel/create/', payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("limit reached", response.data['message'].lower())

    def test_create_staff_by_hotel_admin(self):
        self.client.force_authenticate(user=self.hoteladmin)
        payload = {
            "full_name": "John Staff",
            "email": "john.staff@hotelcrm.com",
            "password": "StaffPassword123",
            "gender": "male",
            "designation": "Receptionist",
            "salary": 25000
        }
        response = self.client.post('/super_admin/staff/create/', payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(response.data['success'])

        # Check User and Staff records are both created
        staff_user = User.objects.get(email="john.staff@hotelcrm.com")
        self.assertEqual(staff_user.role, RoleChoices.STAFF)
        staff_profile = Staff.objects.get(Staff_user=staff_user)
        self.assertEqual(staff_profile.designation, "Receptionist")
        self.assertEqual(staff_profile.owner, self.hoteladmin)

    def test_create_room_type_and_room(self):
        # 1. Create a hotel with 2 floors
        hotel = Hotel.objects.create(
            name="Seaside Resort",
            owner=self.hoteladmin,
            no_of_floors=2,
            address="Beach Road",
            city="Goa"
        )
        floor1 = Floor.objects.create(hotel=hotel, floor_number=1, owner=self.hoteladmin)

        # 2. Hotel admin creates RoomType
        self.client.force_authenticate(user=self.hoteladmin)
        rt_response = self.client.post('/super_admin/room-type/create/', {
            "name": "Deluxe",
            "is_ac": True
        }, format='json')
        self.assertEqual(rt_response.status_code, status.HTTP_201_CREATED)
        room_type_id = rt_response.data['data']['id']

        # 3. Hotel admin creates Room
        room_response = self.client.post('/super_admin/room/create/', {
            "floor_id": str(floor1.id),
            "room_number": "101",
            "room_type_id": room_type_id,
            "is_ac": True,
            "price": 3500,
            "status": RoomStatusChoices.VACANT
        }, format='json')
        self.assertEqual(room_response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(room_response.data['success'])
        self.assertTrue(Room.objects.filter(floor=floor1, room_number="101").exists())

        # 4. Duplicate room on same floor fails
        dup_response = self.client.post('/super_admin/room/create/', {
            "floor_id": str(floor1.id),
            "room_number": "101"
        }, format='json')
        self.assertEqual(dup_response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_hotel_floors_dropdown_isolation(self):
        # Admin 1 hotel
        hotel_admin1 = self.hoteladmin
        hotel1 = Hotel.objects.create(name="Hotel One", owner=hotel_admin1, no_of_floors=2, address="A1", city="C1")
        Floor.objects.create(hotel=hotel1, floor_number=1, owner=hotel_admin1)
        Floor.objects.create(hotel=hotel1, floor_number=2, owner=hotel_admin1)

        # Admin 2 hotel
        admin2 = User.objects.create_admin(email="admin2@hotelcrm.com", password="Pass", full_name="Admin Two")
        hotel2 = Hotel.objects.create(name="Hotel Two", owner=admin2, no_of_floors=3, address="A2", city="C2")
        Floor.objects.create(hotel=hotel2, floor_number=1, owner=admin2)
        Floor.objects.create(hotel=hotel2, floor_number=2, owner=admin2)
        Floor.objects.create(hotel=hotel2, floor_number=3, owner=admin2)

        # Authenticate as Admin 1
        self.client.force_authenticate(user=hotel_admin1)

        # Admin 1 requests floors for their hotel -> gets exactly 2 floors
        res1 = self.client.get(f'/super_admin/hotels/{hotel1.id}/floors/')
        self.assertEqual(res1.status_code, status.HTTP_200_OK)
        floors_returned = res1.data['data']['floors']
        self.assertEqual(len(floors_returned), 2)
        self.assertEqual([f['floor_number'] for f in floors_returned], [1, 2])

        # Admin 1 tries to access Admin 2's hotel floors -> Forbidden (403)
        res2 = self.client.get(f'/super_admin/hotels/{hotel2.id}/floors/')
        self.assertEqual(res2.status_code, status.HTTP_403_FORBIDDEN)

    def test_room_create_cross_hotel_floor_mismatch_fails(self):
        hotel1 = Hotel.objects.create(name="Hotel One", owner=self.hoteladmin, no_of_floors=1, address="A1", city="C1")
        floor1 = Floor.objects.create(hotel=hotel1, floor_number=1, owner=self.hoteladmin)

        hotel2 = Hotel.objects.create(name="Hotel Two", owner=self.hoteladmin, no_of_floors=1, address="A2", city="C2")

        self.client.force_authenticate(user=self.hoteladmin)

        # Try to create room for hotel2 using floor1 (which belongs to hotel1) -> Mismatch 400
        res = self.client.post(f'/super_admin/hotels/{hotel2.id}/rooms/create/', {
            "floor_id": str(floor1.id),
            "room_number": "101"
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("does not belong", res.data['errors'].lower())


    def test_dashboard_stats(self):
        self.client.force_authenticate(user=self.superadmin)
        Hotel.objects.create(name="Dashboard Hotel", owner=self.hoteladmin, no_of_floors=2, address="A", city="C")
        res = self.client.get('/super_admin/dashboard/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertTrue(res.data['success'])
        data = res.data['data']
        self.assertIn("cards", data)
        self.assertIn("monthly_revenue", data)
        self.assertIn("plan_distribution", data)
        self.assertGreaterEqual(data['cards']['total_hotels'], 1)
        self.assertGreaterEqual(data['cards']['total_hotel_admins'], 1)

    def test_hotel_admin_list_and_crud(self):
        self.client.force_authenticate(user=self.superadmin)
        # List all
        list_res = self.client.get('/super_admin/hotel-admins/?search=Hotel')
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertTrue(len(list_res.data['data']) >= 1)

        # Get by ID
        get_res = self.client.get(f'/super_admin/hotel-admins/{self.hoteladmin.id}/')
        self.assertEqual(get_res.status_code, status.HTTP_200_OK)
        self.assertEqual(get_res.data['data']['email'], self.hoteladmin.email)

        # PUT update
        put_res = self.client.put(f'/super_admin/hotel-admins/{self.hoteladmin.id}/', {
            "full_name": "Updated Admin Name",
            "business_name": "Updated Business"
        }, format='json')
        self.assertEqual(put_res.status_code, status.HTTP_200_OK)
        self.hoteladmin.refresh_from_db()
        self.assertEqual(self.hoteladmin.full_name, "Updated Admin Name")
        self.assertEqual(self.hoteladmin.business_name, "Updated Business")

        # DELETE soft-delete
        del_res = self.client.delete(f'/super_admin/hotel-admins/{self.hoteladmin.id}/')
        self.assertEqual(del_res.status_code, status.HTTP_200_OK)
        self.hoteladmin.refresh_from_db()
        self.assertFalse(self.hoteladmin.is_active)

    def test_hotel_crud_and_assign_unlink(self):
        self.client.force_authenticate(user=self.superadmin)
        hotel = Hotel.objects.create(name="Original Hotel", owner=self.hoteladmin, no_of_floors=2, address="A", city="C")

        # Get by id
        get_res = self.client.get(f'/super_admin/hotels/{hotel.id}/')
        self.assertEqual(get_res.status_code, status.HTTP_200_OK)
        self.assertEqual(get_res.data['data']['name'], "Original Hotel")

        # PUT update
        put_res = self.client.put(f'/super_admin/hotels/{hotel.id}/', {
            "name": "Renamed Hotel",
            "city": "Pune"
        }, format='json')
        self.assertEqual(put_res.status_code, status.HTTP_200_OK)
        hotel.refresh_from_db()
        self.assertEqual(hotel.name, "Renamed Hotel")
        self.assertEqual(hotel.city, "Pune")

        # Unlink admin
        unlink_res = self.client.post(f'/super_admin/hotels/{hotel.id}/assign/', {
            "hotel_admin_id": None
        }, format='json')
        self.assertEqual(unlink_res.status_code, status.HTTP_200_OK)
        hotel.refresh_from_db()
        self.assertIsNone(hotel.owner)

        # Reassign admin
        assign_res = self.client.post(f'/super_admin/hotels/{hotel.id}/assign/', {
            "hotel_admin_id": str(self.hoteladmin.id)
        }, format='json')
        self.assertEqual(assign_res.status_code, status.HTTP_200_OK)
        hotel.refresh_from_db()
        self.assertEqual(hotel.owner, self.hoteladmin)

        # DELETE soft-delete
        del_res = self.client.delete(f'/super_admin/hotels/{hotel.id}/')
        self.assertEqual(del_res.status_code, status.HTTP_200_OK)
        hotel.refresh_from_db()
        self.assertFalse(hotel.is_active)

    def test_all_users_list_and_search(self):
        self.client.force_authenticate(user=self.superadmin)
        # Search by role
        role_res = self.client.get('/super_admin/users/?role=hotel_admin')
        self.assertEqual(role_res.status_code, status.HTTP_200_OK)
        self.assertTrue(all(u['role'] == RoleChoices.HOTELADMIN for u in role_res.data['data']))

        # Search by name
        search_res = self.client.get('/super_admin/users/?search=Super')
        self.assertEqual(search_res.status_code, status.HTTP_200_OK)
        self.assertTrue(any(u['full_name'] == "Super Administrator" for u in search_res.data['data']))

    def test_superadmin_profile_and_change_password(self):
        self.client.force_authenticate(user=self.superadmin)
        # GET profile
        prof_res = self.client.get('/super_admin/profile/')
        self.assertEqual(prof_res.status_code, status.HTTP_200_OK)
        self.assertEqual(prof_res.data['data']['email'], "superadmin@hotelcrm.com")

        # PUT profile
        update_res = self.client.put('/super_admin/profile/', {
            "full_name": "Super Admin Master"
        }, format='json')
        self.assertEqual(update_res.status_code, status.HTTP_200_OK)
        self.superadmin.refresh_from_db()
        self.assertEqual(self.superadmin.full_name, "Super Admin Master")

        # Change password
        pwd_res = self.client.post('/super_admin/change-password/', {
            "old_password": "SuperPassword123",
            "new_password": "NewSecretPassword456",
            "confirm_password": "NewSecretPassword456"
        }, format='json')
        self.assertEqual(pwd_res.status_code, status.HTTP_200_OK)
        self.superadmin.refresh_from_db()
        self.assertTrue(self.superadmin.check_password("NewSecretPassword456"))


    def test_create_hotel_admin_with_empty_plan_and_gst(self):
        self.client.force_authenticate(user=self.superadmin)
        payload = {
            "address": "Hyderabad",
            "business_name": "Taj Hotels",
            "email": "ajay@gmail.com",
            "full_name": "Ajay",
            "gender": "male",
            "gst_number": "",
            "is_active": True,
            "mobile": "9863452345",
            "password": "Ajay@123",
            "pincode": "",
            "plan_duration_id": "",
            "state": ""
        }
        response = self.client.post('/super_admin/hotel-admin/create/', payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(response.data['success'])
        created_user = User.objects.get(email="ajay@gmail.com")
        self.assertEqual(created_user.full_name, "Ajay")
        self.assertIsNone(created_user.plan)
        self.assertIsNone(created_user.gst_number)
