"""Exercise the actual admin login with synthetic accounts and no external I/O."""
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import OperationalError
from django.test import Client, RequestFactory, override_settings
from django.urls import resolve, reverse
from django.utils import timezone

from accounts.models import AccountRateLimit
from accounts.security import opaque_key
from core.admin_security import AdminLoginThrottleMiddleware

pytestmark = pytest.mark.django_db


def login(client=None, *, identity="staff@example.test", ip="192.0.2.1", **extra):
    return (client or Client()).post(reverse("admin:login"),
        {"username": identity, "password": "synthetic-wrong-password"}, REMOTE_ADDR=ip, **extra)


def test_unknown_admin_identity_is_limited_across_ips_and_worker_cache_resets():
    statuses = []
    for i in range(11):
        cache.clear()
        identity = "STAFF@EXAMPLE.TEST" if i % 2 else "staff@example.test"
        statuses.append(login(identity=identity, ip=f"192.0.2.{i+1}").status_code)
    assert statuses == [200]*10 + [429]
    response = login(ip="192.0.2.99")
    assert response["Retry-After"] == "900"
    assert response["Cache-Control"] == "no-store"
    assert "staff@example.test" not in response.content.decode()
    assert AccountRateLimit.objects.get(pk=opaque_key("admin-login-identity", "staff@example.test")).count == 10


def test_ip_limit_stops_rotating_identities_before_password_authentication():
    for i in range(20):
        assert login(identity=f"nonexistent-{i}@example.test").status_code == 200
    with patch("django.contrib.auth.authenticate", side_effect=AssertionError("Must not verify another password")):
        assert login(identity="another@example.test").status_code == 429


def test_real_staff_is_limited_and_budget_expires_without_manual_unlock():
    user = get_user_model().objects.create_user(email="staff@example.test", password="Synthetic-staff-password!", is_staff=True)
    now = timezone.now()
    with patch("accounts.security.timezone.now", return_value=now):
        assert all(login().status_code == 200 for _ in range(10))
        client = Client()
        response = client.post(reverse("admin:login"), {"username": user.email, "password": "Synthetic-staff-password!"})
        assert response.status_code == 429
        assert "_auth_user_id" not in client.session
    with patch("accounts.security.timezone.now", return_value=now+timedelta(seconds=901)):
        assert client.post(reverse("admin:login"), {"username": user.email, "password": "Synthetic-staff-password!"}).status_code == 302
        assert client.session["_auth_user_id"] == str(user.pk)


def test_staff_login_redirect_and_session_behavior_is_preserved():
    user = get_user_model().objects.create_user(email="owner@example.test", password="Synthetic-staff-password!", is_staff=True)
    client = Client()
    response = client.post(reverse("admin:login"), {"username": user.email, "password": "Synthetic-staff-password!", "next": reverse("admin:index")})
    assert response.status_code == 302 and response.url == reverse("admin:index")
    assert client.get(reverse("admin:index")).status_code == 200


def test_nonstaff_account_cannot_gain_an_admin_session():
    user = get_user_model().objects.create_user(email="member@example.test", password="Synthetic-member-password!")
    client = Client()
    assert client.post(reverse("admin:login"), {"username": user.email, "password": "Synthetic-member-password!"}).status_code == 200
    assert "_auth_user_id" not in client.session


def test_get_and_invalid_csrf_cannot_lock_out_an_admin_identity():
    client = Client(enforce_csrf_checks=True)
    assert client.get(reverse("admin:login")).status_code == 200
    assert login(client).status_code == 403
    assert not AccountRateLimit.objects.exists()
    # Valid CSRF reaches the normal form and consumes an allowance.
    token = client.cookies["csrftoken"].value
    assert client.post(reverse("admin:login"), {"username": "staff@example.test", "password": "wrong", "csrfmiddlewaretoken": token}).status_code == 200
    assert AccountRateLimit.objects.count() == 2


@pytest.mark.parametrize("trusted", [True, False])
@override_settings(TRUSTED_PROXY_CIDRS=["10.0.0.2/32"])
def test_forwarded_header_rotation_cannot_bypass_admin_ip_budget(trusted):
    peer = "10.0.0.2" if trusted else "198.51.100.8"
    results = [login(identity=f"unknown-{i}@example.test", ip=peer,
        HTTP_X_FORWARDED_FOR=f"203.0.113.{i+1}, 198.51.100.8").status_code for i in range(21)]
    assert results == [200]*20 + [429]


def test_admin_storage_failure_is_unavailable_not_an_unlimited_login():
    with patch("core.admin_security.consume_limits", side_effect=OperationalError("synthetic database outage")):
        response = login()
    assert response.status_code == 503
    assert response["Cache-Control"] == "no-store"
    assert "synthetic" not in response.content.decode()


def test_form_only_admin_protection_does_not_consume_account_api_budgets():
    assert login().status_code == 200
    from accounts.security import reserve_account_email
    assert reserve_account_email("staff@example.test") is True


def test_resolved_admin_login_is_matched_instead_of_a_path_prefix():
    request = RequestFactory().post("/unusual/admin/login/", {"username": "staff@example.test"})
    request.resolver_match = resolve(reverse("admin:login"))
    middleware = AdminLoginThrottleMiddleware(lambda request: None)
    with patch("core.admin_security.consume_limits", return_value=False):
        assert middleware.process_view(request, request.resolver_match.func, (), {}).status_code == 429
    request.resolver_match = resolve(reverse("admin:index"))
    with patch("core.admin_security.consume_limits", side_effect=AssertionError("Not a login")):
        assert middleware.process_view(request, request.resolver_match.func, (), {}) is None
