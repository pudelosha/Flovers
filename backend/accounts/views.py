from __future__ import annotations

import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import DatabaseError, transaction
from django.db.models.deletion import ProtectedError, RestrictedError
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode

from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.throttling import UserRateThrottle
from rest_framework.exceptions import ValidationError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.exceptions import TokenError

from .serializers import (
    RegisterSerializer,
    LoginSerializer,
    LogoutSerializer,
    EmailOnlySerializer,
    ForgotPasswordSerializer,
    ResetPasswordSerializer,
    ChangePasswordSerializer,
    ChangeEmailSerializer,
    DeleteAccountSerializer,
    validate_account_password,
)
from .tasks import send_activation_email_task, send_password_reset_email_task, send_email_change_task
from .tokens import activation_token, reset_password_token
from .security import AccountIPThrottle, LoginIdentityThrottle, reserve_account_email
from .email_changes import start_email_change, confirm_email_change, InvalidEmailChange, EmailChangeThrottled
from core.i18n import t
from core.languages import request_language

User = get_user_model()

logger = logging.getLogger(__name__)

REGISTRATION_MESSAGE = "If this email can be registered, account instructions will be sent."
ACTIVATION_MESSAGE = "If the account exists and is not activated, an email has been sent."
RECOVERY_MESSAGE = "If an account exists for this email, a reset link has been sent."


def ok(message: str, data: dict | None = None, code=status.HTTP_200_OK):
    return Response({"status": "success", "message": message, "data": data or {}}, status=code)


def fail(message: str, errors: dict | None = None, code=status.HTTP_400_BAD_REQUEST):
    payload = {"status": "error", "message": message}
    if errors:
        payload["errors"] = errors
    return Response(payload, status=code)


def _normalize_lang(lang: str | None) -> str:
    default = getattr(settings, "EMAIL_DEFAULT_LANG", "en") or "en"
    if not lang:
        return default
    lang = str(lang).strip().lower()
    supported = set(getattr(settings, "SUPPORTED_LANGS", [])) or {default}
    return lang if lang in supported else default


def _request_lang(request) -> str:
    lang = request.data.get("lang") if hasattr(request, "data") else None
    return _normalize_lang(lang)


class RegisterView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [AccountIPThrottle]

    def post(self, request):
        # inject lang into serializer data (so it can persist ProfileSettings.language)
        data = dict(request.data or {})
        data["lang"] = data.get("lang") or _request_lang(request)

        ser = RegisterSerializer(data=data, context={"request": request, "language": data["lang"]})
        if not ser.is_valid():
            return fail("Registration failed.", ser.errors)

        if not reserve_account_email(ser.validated_data["email"]):
            return ok(REGISTRATION_MESSAGE, code=status.HTTP_201_CREATED)
        try:
            user = ser.save()
        except ValidationError as exc:
            if isinstance(exc.detail, dict) and set(exc.detail) == {"email"} and all(
                    error.code == "unique" for error in exc.detail["email"]):
                return ok(REGISTRATION_MESSAGE, code=status.HTTP_201_CREATED)
            return fail("Registration failed.", exc.detail)
        lang = _request_lang(request)

        try:
            send_activation_email_task.delay(user.id, lang=lang)
        except Exception:
            logger.exception("Failed to enqueue activation email for user_id=%s", user.id)
        # A broker failure must not become an account-existence oracle either.
        return ok(REGISTRATION_MESSAGE, code=status.HTTP_201_CREATED)


class LoginView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [AccountIPThrottle, LoginIdentityThrottle]

    def post(self, request):
        ser = LoginSerializer(data=request.data, context={"request": request})
        if not ser.is_valid():
            msg = ser.errors.get("message", ["Login failed."])[0]
            response = fail(msg, errors=ser.errors)
            if str(ser.errors.get("code", [""])[0]) == "account_not_activated":
                response.data["code"] = "account_not_activated"
            return response

        user = ser.validated_data["user"]
        refresh = RefreshToken.for_user(user)

        data = {
            "access": str(refresh.access_token),
            "refresh": str(refresh),
            "user": {
                "id": user.id,
                "email": user.email,
                "first_name": user.first_name,
                "last_name": user.last_name,
                "date_joined": user.date_joined,
            },
        }
        return ok("Login successful.", data)


class LogoutView(APIView):
    # Possession of the refresh token authorizes revoking only that token.
    # Ignore expired access headers, cookie sessions and any newer login.
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [AccountIPThrottle]

    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            RefreshToken(serializer.validated_data["refresh"]).blacklist()
        except TokenError:
            # Expired, malformed and already-revoked credentials are already
            # unusable. Never reveal which account or token existed.
            pass
        except DatabaseError:
            logger.warning("Refresh-token revocation storage is unavailable")
            return fail("Logout could not be completed. Please try again later.",
                        code=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ActivateAccountView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        uidb64 = request.query_params.get("uid")
        token = request.query_params.get("token")
        if not uidb64 or not token:
            return fail("Activation link is invalid.", code=status.HTTP_400_BAD_REQUEST)

        try:
            uid = force_str(urlsafe_base64_decode(uidb64))
            user = User.objects.get(pk=uid)
        except Exception:
            return fail("Activation link is invalid or expired.", code=status.HTTP_400_BAD_REQUEST)

        if activation_token.check_token(user, token):
            if user.is_active:
                return ok("Account already activated.")
            user.is_active = True
            user.save(update_fields=["is_active"])
            return ok("Account activated successfully.")

        return fail("Activation link is invalid or expired.", code=status.HTTP_400_BAD_REQUEST)


class ResendActivationView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [AccountIPThrottle]

    def post(self, request):
        ser = EmailOnlySerializer(data=request.data)
        if not ser.is_valid():
            return fail("Please provide a valid email address.", ser.errors)

        email = ser.validated_data["email"].strip().lower()
        lang = _request_lang(request)
        if not reserve_account_email(email):
            return ok(ACTIVATION_MESSAGE)

        try:
            user = User.objects.get(email__iexact=email)
        except (User.DoesNotExist, User.MultipleObjectsReturned):
            return ok(ACTIVATION_MESSAGE)

        if user.is_active:
            return ok(ACTIVATION_MESSAGE)

        try:
            send_activation_email_task.delay(user.id, lang=lang)
        except Exception:
            logger.exception("Failed to enqueue activation email resend for user_id=%s", user.id)
        return ok(ACTIVATION_MESSAGE)


class ForgotPasswordView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [AccountIPThrottle]

    def post(self, request):
        ser = ForgotPasswordSerializer(data=request.data)
        if not ser.is_valid():
            return fail("Please provide a valid email address.", ser.errors)

        lang = _request_lang(request)
        email = ser.validated_data["email"].strip().lower()
        if not reserve_account_email(email):
            return ok(RECOVERY_MESSAGE)

        try:
            user = User.objects.get(email__iexact=email)
        except (User.DoesNotExist, User.MultipleObjectsReturned):
            return ok(RECOVERY_MESSAGE)

        if not user.is_active:
            return ok(RECOVERY_MESSAGE)

        try:
            send_password_reset_email_task.delay(user.id, lang=lang)
        except Exception:
            logger.exception("Failed to enqueue password reset email for user_id=%s", user.id)
        return ok(RECOVERY_MESSAGE)


class ResetPasswordView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [AccountIPThrottle]

    def post(self, request):
        ser = ResetPasswordSerializer(data=request.data, context={"request": request})
        if not ser.is_valid():
            return fail("Password reset failed.", ser.errors)

        uidb64 = ser.validated_data["uid"]
        token = ser.validated_data["token"]
        new_password = ser.validated_data["new_password"]

        try:
            uid = force_str(urlsafe_base64_decode(uidb64))
            user = User.objects.get(pk=uid)
        except Exception:
            return fail("Reset token is invalid or expired.", code=status.HTTP_400_BAD_REQUEST)

        if not reset_password_token.check_token(user, token):
            return fail("Reset token is invalid or expired.", code=status.HTTP_400_BAD_REQUEST)

        try:
            validate_account_password(new_password, user=user, context={"request": request})
        except DjangoValidationError as exc:
            return fail("Password reset failed.", {"new_password": exc.messages})

        user.set_password(new_password)
        user.save(update_fields=["password"])
        return ok("Password has been reset successfully.")


class ChangePasswordView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        ser = ChangePasswordSerializer(data=request.data, context={"request": request})
        if not ser.is_valid():
            msg = ser.errors.get("message", ["Password change failed."])[0]
            return fail(msg, errors=ser.errors)

        new_password = ser.validated_data["new_password"]
        user = request.user
        user.set_password(new_password)
        user.save(update_fields=["password"])
        return ok("Password changed successfully.")


class ChangeEmailView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [AccountIPThrottle]

    def post(self, request):
        ser = ChangeEmailSerializer(data=request.data, context={"request": request})
        if not ser.is_valid():
            msg = ser.errors.get("message", ["Email change failed."])[0]
            return fail(msg, errors=ser.errors)

        new_email = ser.validated_data["new_email"]
        try:
            change = start_email_change(request.user.pk, new_email, ser.validated_data["password"])
        except EmailChangeThrottled:
            response = fail(t("accounts.email_change.retry", lang=request_language(request)), code=status.HTTP_429_TOO_MANY_REQUESTS)
            response["Retry-After"] = "60"
            return response
        except (InvalidEmailChange, User.DoesNotExist):
            return fail("Email change could not be requested. Check the address and your password.")
        try:
            send_email_change_task.delay(str(change.pk), str(change.nonce), lang=request_language(request))
        except Exception:
            # This endpoint is authenticated and the current identity is unchanged.
            logger.exception("Failed to enqueue email change for user_id=%s", request.user.pk)
            return fail("Could not send confirmation email at the moment.", code=status.HTTP_503_SERVICE_UNAVAILABLE)
        current_email = User.objects.values_list("email", flat=True).get(pk=request.user.pk)
        return ok(t("accounts.email_change.requested", lang=request_language(request)), {
            "email": current_email, "confirmation_required": True,
        })


class ConfirmEmailChangeView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [AccountIPThrottle]

    def post(self, request):
        token = request.data.get("token") if isinstance(request.data, dict) else None
        if not isinstance(token, str) or len(token) > 1024:
            return fail("Email confirmation link is invalid or expired.")
        try:
            confirm_email_change(token)
        except InvalidEmailChange:
            return fail("Email confirmation link is invalid or expired.")
        return ok(t("accounts.email_change.confirmed", lang=request_language(request)))


class AccountDeletionThrottle(UserRateThrottle):
    scope = "account_deletion"
    rate = "5/hour"


class DeleteAccountView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [AccountDeletionThrottle]

    def delete(self, request):
        serializer = DeleteAccountSerializer(data=request.data)
        if not serializer.is_valid():
            return fail("Enter your current password.", serializer.errors)
        try:
            with transaction.atomic():
                # Match the user-first lock order used by shared care and plant writes.
                user = User.objects.select_for_update().get(pk=request.user.pk)
                if not user.is_active:
                    return fail("Account is inactive.", code=status.HTTP_403_FORBIDDEN)
                if not user.check_password(serializer.validated_data["current_password"]):
                    response = fail("Current password is incorrect.")
                    response.data["code"] = "incorrect_password"
                    return response

                # A plant's protected location would block a plain user cascade.
                # Delete only owned plants first; the enclosing transaction keeps
                # failures atomic, including unexpected legacy cross-owner links.
                plants = user.plant_instances.all()
                plant_ids = list(plants.order_by("pk").values_list("pk", flat=True))
                plants.delete()
                user.delete()
        except (ProtectedError, RestrictedError):
            response = fail("Account deletion could not be completed. Please contact support.", code=status.HTTP_409_CONFLICT)
            response.data["code"] = "deletion_blocked"
            return response
        except User.DoesNotExist:
            return fail("Account is no longer available.", code=status.HTTP_401_UNAUTHORIZED)

        return ok("Account deleted.", {"deleted_plant_ids": plant_ids})
