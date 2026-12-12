
import random
from django.contrib.auth import authenticate
from django.core.cache import cache
from django.utils import timezone

from rest_framework.views import APIView
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework_simplejwt.authentication import JWTAuthentication

from core.utils import error_response, success_response, Response
from core.exception import SerializerError
from core import general
from . import validators, models
from .tasks import send_otp_email_task

class UserRegistrationView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        try:
            validator = validators.UserRegisterValidator(data=request.data)

            if not validator.is_valid():
                raise SerializerError(validator.errors)

            validated_data = validator.validated_data

            email = validated_data.get("email")
            mobile = validated_data.get("mobile")

            # Check duplicate email
            if models.User.objects.filter(email=email).exists():
                return Response(
                    error_response(
                        message="Email already exists",
                        errors="Email already exists"
                    ),
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Check duplicate mobile
            if mobile and models.User.objects.filter(mobile=mobile).exists():
                return Response(
                    error_response(
                        message="Mobile number already exists",
                        errors="Mobile number already exists"
                    ),
                    status=status.HTTP_400_BAD_REQUEST
                )

            password = validated_data.pop("password")

            # Create user using Custom UserManager
            user_obj = models.User.objects.create_user(
                email=email,
                password=password,
                full_name=validated_data.get("full_name"),
                mobile=mobile,
                role=validated_data.get("role"),
                gender=validated_data.get("gender"),
                business_name=validated_data.get("business_name"),
                gst_number=validated_data.get("gst_number"),
                address=validated_data.get("address"),
                state=validated_data.get("state"),
                pincode=validated_data.get("pincode")
            )

            # Save signature if provided
            if validated_data.get("signature"):
                user_obj.signature = validated_data.get("signature")
                user_obj.save()

            return Response(
                success_response(
                    message="User registered successfully",
                    data={
                        "id": str(user_obj.id),
                        "full_name": user_obj.full_name,
                        "email": user_obj.email,
                        "mobile": user_obj.mobile,
                        "role": user_obj.role,
                        "gender": user_obj.gender,
                        "status": user_obj.status
                    }
                ),
                status=status.HTTP_201_CREATED
            )

        except SerializerError as e:
            return Response(
                error_response(
                    message="Validation failed",
                    errors=str(e)
                ),
                status=status.HTTP_400_BAD_REQUEST
            )

        except Exception as e:
            return Response(
                error_response(
                    message="Something went wrong",
                    errors=str(e)
                ),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class UserProfileUpdateView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def put(self, request):
        try:
            user = request.user

            validator = validators.UserUpdateValidator(
                data=request.data,
                partial=True
            )

            if not validator.is_valid():
                raise SerializerError(validator.errors)

            validated_data = validator.validated_data

            # Check duplicate email
            email = validated_data.get("email")

            if email and models.User.objects.filter(email=email).exclude(id=user.id).exists():
                return Response(
                    error_response(
                        message="Email already exists",
                        errors="Email already exists"
                    ),
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Check duplicate mobile
            mobile = validated_data.get("mobile")

            if mobile and models.User.objects.filter(mobile=mobile).exclude(id=user.id).exists():
                return Response(
                    error_response(
                        message="Mobile already exists",
                        errors="Mobile already exists"
                    ),
                    status=status.HTTP_400_BAD_REQUEST
                )

            for key, value in validated_data.items():
                setattr(user, key, value)

            user.save()

            return Response(
                success_response(
                    message="Profile updated successfully",
                    data={
                        "id": str(user.id),
                        "full_name": user.full_name,
                        "email": user.email,
                        "mobile": user.mobile,
                        "role": user.role,
                        "gender": user.gender
                    }
                ),
                status=status.HTTP_200_OK
            )

        except SerializerError as e:
            return Response(
                error_response(
                    message="Validation failed",
                    errors=str(e)
                ),
                status=status.HTTP_400_BAD_REQUEST
            )

        except Exception as e:
            return Response(
                error_response(
                    message="Something went wrong",
                    errors=str(e)
                ),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class LoginView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        try:
            validator = validators.LoginValidator(data=request.data)
            if not validator.is_valid():
                raise SerializerError(validator.errors)

            validated_data = validator.validated_data
            email = validated_data['email']
            role = validated_data['role']
            password = validated_data.get('password')
            otp = validated_data.get('otp')
            send_otp = validated_data.get('send_otp', False)

            # Check if active user exists with email
            try:
                user = models.User.objects.get(email=email, is_active=True)
            except models.User.DoesNotExist:
                return Response(
                    error_response(
                        message="No User Found with the given email.",
                        errors="No User Found with the given email."
                    ),
                    status=status.HTTP_404_NOT_FOUND
                )

            # Check if user matches expected role
            if user.role != role:
                return Response(
                    error_response(
                        message="Role mismatch",
                        errors=f"User does not belong to role '{role}'"
                    ),
                    status=status.HTTP_403_FORBIDDEN
                )

            # Case 1: Request OTP or send_otp is True
            if send_otp or (not password and not otp):
                generated_otp = str(random.randint(100000, 999999))
                # Store OTP in cache for 5 minutes (300 seconds)
                cache_key = f"otp_{email}"
                cache.set(cache_key, generated_otp, timeout=300)

                # Send OTP via Celery task
                send_otp_email_task.delay(email, generated_otp)

                return Response(
                    success_response(
                        message="OTP sent to email successfully.",
                        data={
                            "email": email,
                            "otp": generated_otp,
                            "expiry_seconds": 300
                        }
                    ),
                    status=status.HTTP_200_OK
                )

            # Case 2: Login via OTP
            if otp:
                cache_key = f"otp_{email}"
                cached_otp = cache.get(cache_key)

                if not cached_otp:
                    return Response(
                        error_response(
                            message="OTP expired or not found. Please request a new OTP.",
                            errors={"otp": ["OTP expired or not found."]}
                        ),
                        status=status.HTTP_400_BAD_REQUEST
                    )

                if str(cached_otp) != str(otp):
                    return Response(
                        error_response(
                            message="Invalid OTP.",
                            errors={"otp": ["Incorrect OTP provided."]}
                        ),
                        status=status.HTTP_400_BAD_REQUEST
                    )

                # Remove OTP from cache after successful verification
                cache.delete(cache_key)

                # Update last login timestamp
                user.last_login = timezone.now()
                user.save(update_fields=['last_login'])

                tokens = general.get_tokens_for_user(user)
                return Response(
                    success_response(
                        message="Login successful",
                        data=tokens
                    ),
                    status=status.HTTP_200_OK
                )

            # Case 3: Login via Password
            if password:
                try:
                    user = authenticate(request, username=email, password=password)
                except Exception:
                    user = None

                if not user:
                    return Response(
                        error_response(
                            message="Invalid email or password.",
                            errors={"Password": ["Incorrect Password"]}
                        ),
                        status=status.HTTP_401_UNAUTHORIZED
                    )

                tokens = general.get_tokens_for_user(user)
                return Response(
                    success_response(
                        message="Login successful",
                        data=tokens
                    ),
                    status=status.HTTP_200_OK
                )

        except SerializerError as e:
            return Response(
                error_response(
                    message="Validation failed",
                    errors=str(e)
                ),
                status=status.HTTP_400_BAD_REQUEST
            )
        except Exception as e:
            return Response(
                error_response(
                    message="Something went wrong",
                    errors=str(e)
                ),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
