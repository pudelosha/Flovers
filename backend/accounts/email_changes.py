"""A new email becomes the login identity only after a one-use confirmation."""
from datetime import timedelta
import uuid

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare

from .models import PendingEmailChange
from .security import consume_limits, opaque_key, reserve_account_email

User = get_user_model()
SALT = "accounts.email-change.v1"


class InvalidEmailChange(ValueError):
    pass


class EmailChangeThrottled(Exception):
    pass


def make_confirmation_token(change):
    return signing.dumps({"id": str(change.pk), "nonce": str(change.nonce)}, salt=SALT)


def start_email_change(user_id, new_email, password):
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=user_id, is_active=True)
        if not user.check_password(password) or new_email == user.email:
            raise InvalidEmailChange()
        if User.objects.filter(email__iexact=new_email).exclude(pk=user.pk).exists():
            raise InvalidEmailChange()
        # Limit both the requester and the recipient, including distributed requests.
        if not reserve_account_email(new_email):
            raise EmailChangeThrottled()
        if not consume_limits([(opaque_key("email-change-user", str(user.pk)), 5, 3600)]):
            raise EmailChangeThrottled()
        now = timezone.now()
        change, _ = PendingEmailChange.objects.update_or_create(user=user, defaults={
            "new_email": new_email, "current_email": user.email,
            "password_fingerprint": opaque_key("email-change-password", user.password),
            "nonce": uuid.uuid4(), "created_at": now,
            "expires_at": now + timedelta(seconds=settings.EMAIL_CHANGE_TIMEOUT_SECONDS),
        })
        return change


def confirm_email_change(token):
    try:
        payload = signing.loads(token, salt=SALT, max_age=settings.EMAIL_CHANGE_TIMEOUT_SECONDS)
        request_id = uuid.UUID(payload["id"])
        nonce = uuid.UUID(payload["nonce"])
        # Find the owner first so all mutations use user -> pending-request lock order.
        user_id = PendingEmailChange.objects.values_list("user_id", flat=True).get(pk=request_id)
        with transaction.atomic():
            user = User.objects.select_for_update().get(pk=user_id, is_active=True)
            change = PendingEmailChange.objects.select_for_update().get(pk=request_id, user=user)
            if (change.nonce != nonce or change.expires_at <= timezone.now() or
                    change.current_email != user.email or not constant_time_compare(
                        change.password_fingerprint, opaque_key("email-change-password", user.password))):
                raise InvalidEmailChange()
            if User.objects.filter(email__iexact=change.new_email).exclude(pk=user.pk).exists():
                raise InvalidEmailChange()
            user.email = change.new_email
            user.save(update_fields=["email"])
            change.delete()
            return user
    except (signing.BadSignature, PendingEmailChange.DoesNotExist, User.DoesNotExist,
            IntegrityError, KeyError, TypeError, ValueError, AttributeError) as exc:
        raise InvalidEmailChange() from exc
