"""Exercise the actual production settings, admin cookies and proxy boundary."""
import os
from pathlib import Path
import runpy
from unittest.mock import patch

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.test import Client, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

pytestmark = pytest.mark.django_db
KEYS = {
    "SECRET_KEY": "synthetic-production-settings-secret-key-123456789",
    "JWT_SIGNING_KEY": "synthetic-production-settings-jwt-signing-key-123456789",
}
TRANSPORT_SETTINGS = (
    "MIDDLEWARE", "SECURE_HSTS_SECONDS", "SECURE_HSTS_INCLUDE_SUBDOMAINS",
    "SECURE_HSTS_PRELOAD", "CSRF_COOKIE_SECURE", "SESSION_COOKIE_SECURE",
    "CORS_ALLOW_ALL_ORIGINS", "CORS_ALLOWED_ORIGINS", "CORS_ALLOWED_ORIGIN_REGEXES", "CORS_ALLOW_CREDENTIALS",
)


def load_settings(**environment):
    # Never load the local dotenv or inherit credentials from the invoking shell.
    values = {"LOAD_DOTENV": "False", "DATABASE_URL": "", "USE_POSTGRES": "False", **environment}
    with patch.dict(os.environ, values, clear=True), patch("environ.Env.read_env", side_effect=AssertionError("Unexpected dotenv read")):
        return runpy.run_path(str(Path(__file__).resolve().parents[2] / "app/settings.py"))


@pytest.fixture
def production_https():
    configured = load_settings(APP_ENV="production", **KEYS)
    values = {name: configured[name] for name in TRANSPORT_SETTINGS}
    with override_settings(**values, TRUSTED_PROXY_CIDRS=["10.0.0.2/32"]):
        yield


@pytest.mark.parametrize("debug", ["False", "True"])
def test_production_cookies_and_hsts_are_secure_even_if_debug_is_enabled(debug):
    configured = load_settings(APP_ENV="production", DEBUG=debug, **KEYS)
    assert configured["CSRF_COOKIE_SECURE"] is True
    assert configured["SESSION_COOKIE_SECURE"] is True
    assert configured["SECURE_HSTS_SECONDS"] == 31536000
    assert configured["SECURE_HSTS_INCLUDE_SUBDOMAINS"] is False
    assert configured["SECURE_HSTS_PRELOAD"] is False


@pytest.mark.parametrize("environment", ["development", "test"])
def test_local_http_admin_keeps_working_with_non_production_settings(environment):
    configured = load_settings(APP_ENV=environment, DEBUG="False")
    assert configured["SECURE_HSTS_SECONDS"] == 0
    assert configured["CSRF_COOKIE_SECURE"] is False
    assert configured["SESSION_COOKIE_SECURE"] is False
    with override_settings(**{name: configured[name] for name in TRANSPORT_SETTINGS}):
        response = Client().get(reverse("admin:login"))
    assert response.status_code == 200
    assert not response.cookies[settings.CSRF_COOKIE_NAME]["secure"]
    assert "Strict-Transport-Security" not in response


def test_hsts_supports_a_short_initial_rollout_and_rejects_negative_durations():
    configured = load_settings(APP_ENV="production", SECURE_HSTS_SECONDS="3600", **KEYS)
    with override_settings(**{name: configured[name] for name in TRANSPORT_SETTINGS}):
        response = Client().get(reverse("admin:login"), secure=True)
    assert response["Strict-Transport-Security"] == "max-age=3600"
    with pytest.raises(ImproperlyConfigured, match="SECURE_HSTS_SECONDS"):
        load_settings(APP_ENV="production", SECURE_HSTS_SECONDS="-1", **KEYS)


def test_https_admin_login_sets_a_secure_csrf_cookie(production_https):
    response = Client().get(reverse("admin:login"), secure=True)
    assert response.status_code == 200
    assert response["Strict-Transport-Security"] == "max-age=31536000"
    cookie = response.cookies[settings.CSRF_COOKIE_NAME]
    assert cookie["secure"] is True
    assert cookie["samesite"] == "Lax"
    assert cookie["domain"] == ""
    assert cookie["path"] == "/"


def test_successful_admin_login_sets_secure_session_and_preserves_csrf_protection(production_https):
    password = "synthetic-admin-password-123"
    user = get_user_model().objects.create_user(
        email="https-admin@example.test", password=password,
        is_active=True, is_staff=True, is_superuser=True,
    )
    client = Client(enforce_csrf_checks=True)
    login = reverse("admin:login")
    initial = client.get(login, secure=True)
    response = client.post(login, {
        "username": user.email, "password": password,
        "csrfmiddlewaretoken": initial.cookies[settings.CSRF_COOKIE_NAME].value,
    }, secure=True, HTTP_ORIGIN="https://testserver")
    assert response.status_code == 302
    assert response["Strict-Transport-Security"] == "max-age=31536000"
    assert response.cookies[settings.SESSION_COOKIE_NAME]["secure"] is True
    assert response.cookies[settings.SESSION_COOKIE_NAME]["httponly"] is True
    assert response.cookies[settings.CSRF_COOKIE_NAME]["secure"] is True
    assert client.get(reverse("admin:index"), secure=True).status_code == 200


@pytest.mark.parametrize("method,path,expected", [
    ("get", "/nonexistent-https-security-fixture/", 404),
    ("post", "/admin/login/", 403),
])
def test_https_error_responses_have_hsts_without_weakening_csrf(production_https, method, path, expected):
    client = Client(enforce_csrf_checks=True)
    response = getattr(client, method)(path, secure=True)
    assert response.status_code == expected
    assert response["Strict-Transport-Security"] == "max-age=31536000"


def test_trusted_tls_proxy_enables_hsts_without_a_redirect_loop(production_https):
    response = Client().get(reverse("admin:login"), REMOTE_ADDR="10.0.0.2", HTTP_X_FORWARDED_PROTO="https")
    assert response.status_code == 200
    assert response.wsgi_request.is_secure()
    assert response["Strict-Transport-Security"] == "max-age=31536000"
    assert response.cookies[settings.CSRF_COOKIE_NAME]["secure"] is True


@pytest.mark.parametrize("proto", ["", "https"])
def test_plain_http_and_spoofed_tls_do_not_emit_hsts(production_https, proto):
    response = Client().get(reverse("admin:login"), REMOTE_ADDR="198.51.100.8", HTTP_X_FORWARDED_PROTO=proto)
    assert not response.wsgi_request.is_secure()
    assert "Strict-Transport-Security" not in response
    # Even a direct HTTP request must not downgrade the production cookie.
    assert response.cookies[settings.CSRF_COOKIE_NAME]["secure"] is True


def test_cors_preflight_keeps_cors_headers_and_also_receives_hsts(production_https):
    response = Client().options(reverse("profile-settings"), secure=True,
                                HTTP_ORIGIN="https://flovers.app",
                                HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET")
    assert response.status_code == 200
    assert response["Access-Control-Allow-Origin"] == "https://flovers.app"
    assert response["Strict-Transport-Security"] == "max-age=31536000"


@pytest.mark.parametrize("debug", ["False", "True"])
def test_production_cors_is_an_exact_allowlist_and_env_flags_cannot_reopen_it(debug):
    configured = load_settings(APP_ENV="production", DEBUG=debug, CORS_ALLOW_ALL_ORIGINS="True",
                               CORS_ALLOWED_ORIGIN_REGEXES=".*", CORS_ALLOW_CREDENTIALS="True", **KEYS)
    assert configured["CORS_ALLOW_ALL_ORIGINS"] is False
    assert configured["CORS_ALLOW_CREDENTIALS"] is False
    assert configured["CORS_ALLOWED_ORIGIN_REGEXES"] == []
    assert configured["CORS_ALLOWED_ORIGINS"] == ["https://flovers.app", "https://www.flovers.app"]


@pytest.mark.parametrize("origin", [
    "*", "null", "file://", "http://flovers.app", "https://*.flovers.app",
    "https://flovers.app/", "https://flovers.app/path", "https://flovers.app?x=1",
    "https://flovers.app?", "https://flovers.app#section", "https://flovers.app#",
    "https://user:password@flovers.app", "https://flovers.app:bad",
    "https://flovers.app:65536", "https:///flovers.app", "https://flo vers.app",
])
def test_invalid_production_cors_configuration_fails_closed(origin):
    with pytest.raises(ImproperlyConfigured, match="CORS_ALLOWED_ORIGINS"):
        load_settings(APP_ENV="production", CORS_ALLOWED_ORIGINS=origin, **KEYS)


@pytest.mark.parametrize("environment", ["development", "test"])
def test_local_browser_development_uses_explicit_ports_instead_of_wildcards(environment):
    configured = load_settings(APP_ENV=environment)
    assert configured["CORS_ALLOW_ALL_ORIGINS"] is False
    assert set(configured["CORS_ALLOWED_ORIGINS"]) == {
        "http://localhost:5173", "http://127.0.0.1:5173",
        "http://localhost:4173", "http://127.0.0.1:4173",
    }
    with override_settings(**{name: configured[name] for name in TRANSPORT_SETTINGS}):
        response = Client().options(reverse("profile-support-public-contact"),
                                    HTTP_ORIGIN="http://localhost:5173",
                                    HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST")
    assert response["Access-Control-Allow-Origin"] == "http://localhost:5173"


@pytest.mark.parametrize("origin", ["https://flovers.app", "https://www.flovers.app"])
def test_approved_website_contact_form_preflight_and_post_keep_working(production_https, origin):
    client = APIClient()
    url = reverse("profile-support-public-contact")
    preflight = client.options(url, secure=True, HTTP_ORIGIN=origin,
                               HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
                               HTTP_ACCESS_CONTROL_REQUEST_HEADERS="content-type")
    assert preflight.status_code == 200
    assert preflight["Access-Control-Allow-Origin"] == origin
    assert "POST" in preflight["Access-Control-Allow-Methods"]
    assert "content-type" in preflight["Access-Control-Allow-Headers"]
    assert "Access-Control-Allow-Credentials" not in preflight
    with patch("profiles.views_support.send_templated_email", return_value=True) as delivery:
        response = client.post(url, {
            "email": "synthetic-cors@example.test", "subject": "Synthetic contact",
            "message": "Synthetic isolated request", "copy_to_user": False,
        }, format="json", secure=True, HTTP_ORIGIN=origin, HTTP_ACCEPT_LANGUAGE="pl")
    assert response.status_code == 200
    delivery.assert_called_once()
    assert response["Access-Control-Allow-Origin"] == origin
    assert "origin" in response["Vary"].lower()
    assert "Access-Control-Allow-Credentials" not in response


@pytest.mark.parametrize("origin", [
    "https://unrelated.example.test", "https://flovers.app.attacker.test",
    "https://sub.flovers.app", "http://flovers.app", "https://flovers.app:8443",
    "http://localhost:5173", "https://pudelosha.github.io", "null", "file://",
])
def test_unlisted_browser_origins_have_no_cors_access_on_preflight_or_response(production_https, origin):
    client = Client()
    preflight = client.options(reverse("profile-support-public-contact"), secure=True,
                               HTTP_ORIGIN=origin, HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST")
    assert "Access-Control-Allow-Origin" not in preflight
    assert "Access-Control-Allow-Credentials" not in preflight
    assert preflight["Strict-Transport-Security"] == "max-age=31536000"
    response = client.get(reverse("admin:login"), secure=True, HTTP_ORIGIN=origin)
    assert response.status_code == 200  # CORS controls browser sharing, not request authentication.
    assert "Access-Control-Allow-Origin" not in response


def test_explicit_cors_configuration_replaces_defaults_and_can_deny_all_browser_origins():
    configured = load_settings(APP_ENV="production", CORS_ALLOWED_ORIGINS="https://approved.example.test:8443", **KEYS)
    with override_settings(**{name: configured[name] for name in TRANSPORT_SETTINGS}):
        for origin, permitted in [("https://approved.example.test:8443", True), ("https://flovers.app", False)]:
            response = Client().options(reverse("profile-support-public-contact"), secure=True,
                                        HTTP_ORIGIN=origin, HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST")
            assert ("Access-Control-Allow-Origin" in response) is permitted
    configured = load_settings(APP_ENV="production", CORS_ALLOWED_ORIGINS="", **KEYS)
    assert configured["CORS_ALLOWED_ORIGINS"] == []
    with override_settings(**{name: configured[name] for name in TRANSPORT_SETTINGS}):
        response = Client().options(reverse("profile-support-public-contact"), secure=True,
                                    HTTP_ORIGIN="https://flovers.app", HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST")
    assert "Access-Control-Allow-Origin" not in response


def test_allowed_browser_origin_does_not_bypass_private_api_authentication(production_https):
    response = APIClient().get(reverse("profile-settings"), secure=True, HTTP_ORIGIN="https://flovers.app")
    assert response.status_code == 401
    assert response["Access-Control-Allow-Origin"] == "https://flovers.app"


def test_native_requests_without_origin_remain_supported(production_https):
    response = Client().get(reverse("admin:login"), secure=True)
    assert response.status_code == 200
    assert "Access-Control-Allow-Origin" not in response
