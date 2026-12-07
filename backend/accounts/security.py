"""Database-backed auth limits, independent of process-local throttle caches."""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from rest_framework.throttling import BaseThrottle

from .models import AccountRateLimit


def opaque_key(scope, value):
    return salted_hmac("accounts.security." + scope, value, algorithm="sha256").hexdigest()


def consume_limits(limits, *, now=None):
    """Consume all budgets or none; unique rows + ordered locks serialize processes."""
    now = now or timezone.now()
    rows = []
    with transaction.atomic():
        for key, maximum, seconds in sorted(limits):
            AccountRateLimit.objects.get_or_create(key=key, defaults={"window_started_at": now})
            row = AccountRateLimit.objects.select_for_update().get(pk=key)
            if now >= row.window_started_at + timedelta(seconds=seconds):
                row.window_started_at, row.count = now, 0
            if row.count >= maximum:
                return False
            rows.append(row)
        for row in rows:
            row.count += 1
            row.save(update_fields=["window_started_at", "count"])
    return True


def reserve_account_email(email):
    # One combined recipient budget for activation, recovery and email changes.
    # Taking it for unknown addresses too keeps responses independent of account state.
    email = email.strip().lower()
    return consume_limits([
        (opaque_key("mail-cooldown", email), 1, 60),
        (opaque_key("mail-hour", email), 5, 3600),
        (opaque_key("mail-day", email), 10, 86400),
    ])


class AccountIPThrottle(BaseThrottle):
    def allow_request(self, request, view):
        # get_ident uses the address sanitized by TrustedProxyHeadersMiddleware.
        return consume_limits([(opaque_key("auth-ip", self.get_ident(request)), 20, 60)])

    def wait(self):
        return 60


class LoginIdentityThrottle(BaseThrottle):
    def allow_request(self, request, view):
        data = request.data
        email = data.get("email") if isinstance(data, dict) else None
        if not isinstance(email, str) or not email.strip() or len(email) > 254:
            return True
        return consume_limits([(opaque_key("login-email", email.strip().lower()), 10, 60)])

    def wait(self):
        return 60
