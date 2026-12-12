from django.test import TestCase
from django.core.cache import cache
from rest_framework.test import APIClient
from rest_framework import status
from authentication.models import User, RoleChoices
from unittest.mock import patch


class LoginViewTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        cache.clear()
        self.password = "ValidPassword123"
        self.user = User.objects.create_user(
            email="admin@hotelcrm.com",
            password=self.password,
            full_name="Admin Test",
            role=RoleChoices.HOTELADMIN,
            is_active=True
        )

    def test_user_not_found(self):
        response = self.client.post('/authentication/login/', {
            "email": "nonexistent@hotelcrm.com",
            "role": RoleChoices.HOTELADMIN,
            "password": "somepassword"
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertFalse(response.data['success'])

    def test_role_mismatch(self):
        response = self.client.post('/authentication/login/', {
            "email": "admin@hotelcrm.com",
            "role": RoleChoices.STAFF,
            "password": self.password
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(response.data['success'])

    def test_password_login_success(self):
        response = self.client.post('/authentication/login/', {
            "email": "admin@hotelcrm.com",
            "role": RoleChoices.HOTELADMIN,
            "password": self.password
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertIn('access', response.data['data'])
        self.assertIn('refresh', response.data['data'])

    def test_password_login_wrong_password(self):
        response = self.client.post('/authentication/login/', {
            "email": "admin@hotelcrm.com",
            "role": RoleChoices.HOTELADMIN,
            "password": "WrongPassword"
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertFalse(response.data['success'])

    @patch('authentication.tasks.send_otp_email_task.delay')
    def test_send_otp_success(self, mock_task):
        response = self.client.post('/authentication/login/', {
            "email": "admin@hotelcrm.com",
            "role": RoleChoices.HOTELADMIN,
            "send_otp": True
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertIn("OTP sent to email successfully", response.data['message'])

        cached_otp = cache.get("otp_admin@hotelcrm.com")
        self.assertIsNotNone(cached_otp)
        self.assertEqual(len(cached_otp), 6)
        mock_task.assert_called_once_with("admin@hotelcrm.com", cached_otp)

    def test_otp_login_success(self):
        cache.set("otp_admin@hotelcrm.com", "123456", timeout=300)
        response = self.client.post('/authentication/login/', {
            "email": "admin@hotelcrm.com",
            "role": RoleChoices.HOTELADMIN,
            "otp": "123456"
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertIn('access', response.data['data'])
        # OTP must be removed after successful login
        self.assertIsNone(cache.get("otp_admin@hotelcrm.com"))

    def test_otp_login_invalid_otp(self):
        cache.set("otp_admin@hotelcrm.com", "123456", timeout=300)
        response = self.client.post('/authentication/login/', {
            "email": "admin@hotelcrm.com",
            "role": RoleChoices.HOTELADMIN,
            "otp": "654321"
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(response.data['success'])

    def test_otp_login_expired_or_not_requested(self):
        response = self.client.post('/authentication/login/', {
            "email": "admin@hotelcrm.com",
            "role": RoleChoices.HOTELADMIN,
            "otp": "123456"
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("expired", response.data['message'].lower())
