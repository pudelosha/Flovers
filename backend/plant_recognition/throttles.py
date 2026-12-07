from django.conf import settings
from rest_framework.throttling import BaseThrottle

from accounts.security import consume_limits, opaque_key
from .errors import RecognitionError


class RecognitionThrottle(BaseThrottle):
    """Spend atomic user and source-IP budgets before reading an upload."""

    def allow_request(self, request, view):
        if request.method != "POST":
            return True
        user = str(request.user.pk)
        limits = [
            (opaque_key("recognition-user-minute", user), settings.RECOGNITION_USER_MINUTE_LIMIT, 60),
            (opaque_key("recognition-user-hour", user), settings.RECOGNITION_USER_HOUR_LIMIT, 3600),
            (opaque_key("recognition-ip-minute", self.get_ident(request)), settings.RECOGNITION_IP_MINUTE_LIMIT, 60),
        ]
        if not consume_limits(limits):
            raise RecognitionError("recognition_rate_limited")
        return True
