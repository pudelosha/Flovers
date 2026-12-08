"""Bound admin authentication work using shared database admission budgets."""
import logging
import unicodedata

from django.db import DatabaseError
from django.http import HttpResponse
from django.utils.translation import gettext as _
from django.utils.deprecation import MiddlewareMixin

from accounts.security import consume_limits, opaque_key

logger = logging.getLogger(__name__)


class AdminLoginThrottleMiddleware(MiddlewareMixin):
    # process_view runs after CSRF validation. Invalid CSRF requests never spend
    # an account's allowance; the resolver prevents path-prefix bypasses.
    def process_view(self, request, view_func, view_args, view_kwargs):
        match = request.resolver_match
        if request.method != "POST" or not match or match.app_name != "admin" or match.url_name != "login":
            return None
        limits = [(opaque_key("admin-login-ip", request.META.get("REMOTE_ADDR", "")), 20, 900)]
        identity = request.POST.get("username", "")
        if identity and len(identity) <= 254:
            identity = unicodedata.normalize("NFKC", identity).strip().casefold()
            limits.append((opaque_key("admin-login-identity", identity), 10, 900))
        try:
            admitted = consume_limits(limits)
        except DatabaseError:
            logger.warning("Admin login admission storage is unavailable")
            return self.response(_("Login is temporarily unavailable. Please try again later."), 503)
        if not admitted:
            response = self.response(_("Too many login attempts. Please try again later."), 429)
            response["Retry-After"] = "900"
            return response
        return None

    @staticmethod
    def response(message, status):
        response = HttpResponse(message, status=status, content_type="text/plain; charset=utf-8")
        response["Cache-Control"] = "no-store"
        return response
