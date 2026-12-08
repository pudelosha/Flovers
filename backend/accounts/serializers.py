from django.contrib.auth import get_user_model, password_validation
from django.conf import settings
from django.core.validators import EmailValidator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.utils.translation import gettext_lazy as _
from django.utils.translation import override
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.utils import get_md5_hash_password

from profiles.models import ProfileSettings
from core.languages import request_language

User = get_user_model()


def validate_account_password(password, *, user=None, context=None):
    context = context or {}
    language = context.get("language") or request_language(context.get("request"))
    with override(language):
        password_validation.validate_password(password, user=user)


class RegisterSerializer(serializers.Serializer):
    email = serializers.EmailField(validators=[EmailValidator()])
    password = serializers.CharField(write_only=True, min_length=8, max_length=128)
    first_name = serializers.CharField(required=False, allow_blank=True, max_length=50)
    last_name = serializers.CharField(required=False, allow_blank=True, max_length=50)
    lang = serializers.CharField(required=False, allow_blank=True, max_length=8)

    def validate_email(self, value):
        # Uniqueness is enforced on save. Public signup must not reveal accounts.
        return User.objects.normalize_email(value)

    def validate_lang(self, value: str):
        value = (value or "").strip().lower()
        if not value:
            return "en"
        if "-" in value:
            value = value.split("-", 1)[0]
        allowed = set(settings.SUPPORTED_LANGS)
        return value if value in allowed else "en"

    def validate_password(self, value):
        identity = User()
        for field in ("email", "first_name", "last_name"):
            attribute = self.initial_data.get(field, "")
            if isinstance(attribute, str):
                setattr(identity, field, attribute)
        validate_account_password(value, user=identity, context=self.context)
        return value

    def create(self, validated_data):
        lang = validated_data.pop("lang", "en") or "en"

        try:
            with transaction.atomic():
                user = User.objects.create_user(
                    email=validated_data["email"],
                    password=validated_data["password"],
                    first_name=validated_data.get("first_name", ""),
                    last_name=validated_data.get("last_name", ""),
                    is_active=False,
                )
                ProfileSettings.objects.update_or_create(user=user, defaults={"language": lang})
        except IntegrityError:
            if User.objects.filter(email__iexact=validated_data["email"]).exists():
                raise serializers.ValidationError({"email": [_("Email is already taken.")]}, code="unique")
            raise

        return user


class PasswordAwareTokenRefreshSerializer(TokenRefreshSerializer):
    """Apply the same password-revocation check to refresh and access tokens."""

    def validate(self, attrs):
        refresh = self.token_class(attrs["refresh"])
        user_id = refresh.get(api_settings.USER_ID_CLAIM)
        try:
            user = User.objects.get(**{api_settings.USER_ID_FIELD: user_id})
        except (User.DoesNotExist, TypeError, ValueError):
            raise AuthenticationFailed("Invalid refresh token.", code="token_not_valid")
        if not user.is_active:
            raise AuthenticationFailed("Account is inactive.", code="user_inactive")
        if refresh.get(api_settings.REVOKE_TOKEN_CLAIM) != get_md5_hash_password(user.password):
            raise AuthenticationFailed("Password has changed. Please log in again.", code="password_changed")
        return super().validate(attrs)


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)

    def validate(self, attrs):
        email = attrs.get("email", "").strip()
        password = attrs.get("password")

        try:
            user = User.objects.get(email__iexact=email)
        except (User.DoesNotExist, User.MultipleObjectsReturned):
            # Match the password-hashing cost of an existing account.
            User().set_password(password)
            raise serializers.ValidationError({"message": _("Invalid credentials.")})

        if not user.check_password(password):
            raise serializers.ValidationError({"message": _("Invalid credentials.")})

        if not user.is_active:
            raise serializers.ValidationError({
                "message": _("Account is not activated."),
                "code": "account_not_activated",
            })

        attrs["user"] = user
        return attrs


class EmailOnlySerializer(serializers.Serializer):
    email = serializers.EmailField()


class DeleteAccountSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True, max_length=128, trim_whitespace=False)


class ForgotPasswordSerializer(serializers.Serializer):
    email = serializers.EmailField()


class ResetPasswordSerializer(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    new_password = serializers.CharField(write_only=True, min_length=8, max_length=128)

    def validate_new_password(self, value):
        validate_account_password(value, context=self.context)
        return value

class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True, min_length=8, max_length=128)

    def validate(self, attrs):
        user = self.context["request"].user
        current = attrs.get("current_password")
        new = attrs.get("new_password")

        if not user.check_password(current):
            raise serializers.ValidationError({"message": _("Current password is incorrect.")})

        try:
            validate_account_password(new, user=user, context=self.context)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"new_password": exc.messages})
        return attrs

class ChangeEmailSerializer(serializers.Serializer):
    new_email = serializers.EmailField(validators=[EmailValidator()])
    password = serializers.CharField(write_only=True)

    def validate(self, attrs):
        user = self.context["request"].user
        new_email = attrs.get("new_email", "").strip().lower()
        pwd = attrs.get("password")

        if not user.check_password(pwd):
            raise serializers.ValidationError({"message": _("Password is incorrect.")})

        if User.objects.filter(email__iexact=new_email).exclude(pk=user.pk).exists():
            raise serializers.ValidationError({"message": _("This email is already in use.")})

        attrs["new_email"] = new_email
        return attrs


class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField(write_only=True, max_length=4096, trim_whitespace=False)
