"""Shared admission budgets for the anonymous, support-inbox-only contact form."""
from rest_framework.exceptions import APIException
from rest_framework.throttling import BaseThrottle

from accounts.security import consume_limits, opaque_key


class PublicSupportRateLimited(APIException):
    status_code = 429
    default_detail = "Too many messages. Please try again later."
    default_code = "throttled"
    # Keep the prose translatable rather than appending English countdown text.
    wait = 3600


class PublicSupportUnavailable(APIException):
    status_code = 503
    default_detail = "Could not send your message. Please try again later."
    default_code = "support_unavailable"


class PublicSupportIPThrottle(BaseThrottle):
    def allow_request(self, request, view):
        address = self.get_ident(request)  # sanitized by TrustedProxyHeadersMiddleware
        return consume_limits([
            (opaque_key("public-support-ip-hour", address), 5, 3600),
            (opaque_key("public-support-ip-day", address), 20, 86400),
        ])

    def wait(self):
        return 3600


def reserve_public_support_message(email):
    """Sender and inbox allowances are independent of account-recovery budgets.

    All four counters are admitted together, across processes. Delivery failures
    still spend the allowance so provider outages cannot cause an unbounded retry
    loop. Only HMAC identifiers are persisted by the shared limiter.
    """
    sender = email.strip().lower()
    return consume_limits([
        (opaque_key("public-support-sender-hour", sender), 5, 3600),
        (opaque_key("public-support-sender-day", sender), 10, 86400),
        (opaque_key("public-support-global-hour", "inbox"), 50, 3600),
        (opaque_key("public-support-global-day", "inbox"), 200, 86400),
    ])
