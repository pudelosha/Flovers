from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.db import OperationalError
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework.test import APIClient

from accounts.email_changes import make_confirmation_token
from accounts.models import AccountRateLimit, PendingEmailChange
from accounts.security import consume_limits, opaque_key, reserve_account_email
from accounts.tasks import send_email_change_task
from accounts.tokens import reset_password_token
from accounts.views import ACTIVATION_MESSAGE, RECOVERY_MESSAGE, REGISTRATION_MESSAGE

User = get_user_model()
PASSWORD = "existing-strong-password-123"
pytestmark = pytest.mark.django_db


@pytest.fixture
def account():
    user = User.objects.create_user(email="original@example.test", password=PASSWORD, is_active=True)
    client = APIClient()
    client.force_authenticate(user)
    return user, client


def request_change(account, address="verified-new@example.test"):
    user, client = account
    with patch("accounts.views.send_email_change_task.delay") as queue:
        response = client.post(reverse("change-email"), {"new_email": address, "password": PASSWORD}, format="json")
    assert response.status_code == 200, response.data
    return PendingEmailChange.objects.get(user=user), queue


@pytest.mark.parametrize("password", ["12345678", "987654321098", "password", "qwerty123"])
@pytest.mark.parametrize("operation", ["register", "reset", "change"])
def test_weak_new_passwords_are_rejected_without_changing_identity(account, password, operation):
    user, client = account
    if operation == "register":
        response = APIClient().post(reverse("register"), {"email": "new@example.test", "password": password}, format="json")
    elif operation == "reset":
        response = APIClient().post(reverse("reset-password"), {
            "uid": urlsafe_base64_encode(force_bytes(user.pk)), "token": reset_password_token.make_token(user),
            "new_password": password,
        }, format="json")
    else:
        response = client.post(reverse("change-password"), {"current_password": PASSWORD, "new_password": password}, format="json")
    assert response.status_code == 400
    assert ("password" if operation == "register" else "new_password") in response.data["errors"]
    user.refresh_from_db()
    assert user.check_password(PASSWORD)
    assert not User.objects.filter(email="new@example.test").exists()


@pytest.mark.parametrize("operation", ["register", "reset", "change"])
def test_new_password_cannot_match_account_identity(account, operation):
    user, client = account
    password = "original@example.test"
    if operation == "register":
        response = APIClient().post(reverse("register"), {"email": user.email, "password": password}, format="json")
    elif operation == "reset":
        response = APIClient().post(reverse("reset-password"), {
            "uid": urlsafe_base64_encode(force_bytes(user.pk)), "token": reset_password_token.make_token(user),
            "new_password": password,
        }, format="json")
    else:
        response = client.post(reverse("change-password"), {"current_password": PASSWORD, "new_password": password}, format="json")
    assert response.status_code == 400
    assert "similar" in str(response.data["errors"])


def test_strong_eight_character_password_and_existing_weak_login_still_work():
    with patch("accounts.views.send_activation_email_task.delay"):
        response = APIClient().post(reverse("register"), {"email": "new@example.test", "password": "Tz&7mQ!8"}, format="json")
    assert response.status_code == 201
    user = User.objects.create_user(email="legacy@example.test", password="12345678", is_active=True)
    response = APIClient().post(reverse("login"), {"email": user.email, "password": "12345678"}, format="json")
    assert response.status_code == 200


def test_invalid_signup_identity_fields_return_validation_errors_instead_of_crashing():
    response = APIClient().post(reverse("register"), {
        "email": "new@example.test", "first_name": {"unexpected": "object"}, "password": "valid-password-123",
    }, format="json")
    assert response.status_code == 400
    assert "first_name" in response.json()["errors"]


def test_password_policy_error_is_localized_and_attached_to_the_field(account):
    response = account[1].post(reverse("change-password"), {
        "current_password": PASSWORD, "new_password": "12345678",
    }, format="json", HTTP_ACCEPT_LANGUAGE="pl")
    assert response.status_code == 400
    errors = response.json()["errors"]["new_password"]
    assert any("hasł" in message.lower() for message in errors)
    assert all("This password" not in message for message in errors)


@pytest.mark.parametrize("endpoint,expected", [
    ("resend-activation", ACTIVATION_MESSAGE), ("forgot-password", RECOVERY_MESSAGE),
])
def test_recovery_payload_does_not_disclose_account_state_or_broker_failure(endpoint, expected):
    User.objects.create_user(email="active@example.test", password=PASSWORD, is_active=True)
    User.objects.create_user(email="inactive@example.test", password=PASSWORD, is_active=False)
    results = []
    with patch("accounts.views.send_activation_email_task.delay", side_effect=RuntimeError("synthetic broker down")), \
            patch("accounts.views.send_password_reset_email_task.delay", side_effect=RuntimeError("synthetic broker down")):
        for address in ["active@example.test", "inactive@example.test", "absent@example.test"]:
            response = APIClient().post(reverse(endpoint), {"email": address}, format="json")
            assert response.status_code == 200
            results.append(response.json())
    assert results == [{"status": "success", "message": expected, "data": {}}] * 3


def test_signup_does_not_disclose_existing_account_or_replace_password():
    existing = User.objects.create_user(email="existing@example.test", password=PASSWORD, is_active=True)
    results = []
    with patch("accounts.views.send_activation_email_task.delay", side_effect=RuntimeError("synthetic broker down")):
        for email in (existing.email, "new@example.test"):
            response = APIClient().post(reverse("register"), {"email": email, "password": "unrelated-password-456"}, format="json")
            assert response.status_code == 201
            results.append(response.json())
    assert results[0] == results[1] == {"status": "success", "message": REGISTRATION_MESSAGE, "data": {}}
    existing.refresh_from_db()
    assert existing.is_active and existing.check_password(PASSWORD)


@pytest.mark.parametrize("endpoint", ["activate", "reset-password"])
def test_invalid_proof_does_not_reveal_whether_user_id_exists(endpoint):
    active = User.objects.create_user(email="active@example.test", password=PASSWORD, is_active=True)
    inactive = User.objects.create_user(email="inactive@example.test", password=PASSWORD, is_active=False)
    results = []
    for pk in [active.pk, inactive.pk, inactive.pk + 10000]:
        payload = {"uid": urlsafe_base64_encode(force_bytes(pk)), "token": "invalid-token"}
        if endpoint == "reset-password":
            payload["new_password"] = "proposed-strong-password-456"
            response = APIClient().post(reverse(endpoint), payload, format="json")
        else:
            response = APIClient().get(reverse(endpoint), payload)
        assert response.status_code == 400
        results.append(response.json())
    assert results[0] == results[1] == results[2]


@pytest.mark.parametrize("endpoint,active,task", [
    ("forgot-password", True, "send_password_reset_email_task"),
    ("resend-activation", False, "send_activation_email_task"),
])
def test_recipient_cooldown_survives_cache_clear_case_changes_and_different_ips(endpoint, active, task):
    user = User.objects.create_user(email="recipient@example.test", password=PASSWORD, is_active=active)
    with patch("accounts.views." + task + ".delay") as queue:
        for index, email in enumerate([user.email, user.email.upper(), user.email]):
            cache.clear()
            response = APIClient().post(reverse(endpoint), {"email": email}, format="json", REMOTE_ADDR=f"127.0.0.{index + 2}")
            assert response.status_code == 200
        assert queue.call_count == 1


def test_email_budgets_are_shared_across_purposes_and_enforce_hour_day_and_retry_delay():
    now = timezone.now()
    with patch("accounts.security.timezone.now", return_value=now):
        assert reserve_account_email("recipient@example.test")
        assert not reserve_account_email("RECIPIENT@example.test")
    for index in range(1, 5):
        with patch("accounts.security.timezone.now", return_value=now + timedelta(seconds=index * 61)):
            assert reserve_account_email("recipient@example.test")
    with patch("accounts.security.timezone.now", return_value=now + timedelta(minutes=10)):
        assert not reserve_account_email("recipient@example.test")
        assert reserve_account_email("another@example.test")
    for index in range(5):
        with patch("accounts.security.timezone.now", return_value=now + timedelta(hours=2, seconds=index * 61)):
            assert reserve_account_email("recipient@example.test")
    with patch("accounts.security.timezone.now", return_value=now + timedelta(hours=4)):
        assert not reserve_account_email("recipient@example.test")
    with patch("accounts.security.timezone.now", return_value=now + timedelta(days=1, seconds=1)):
        assert reserve_account_email("recipient@example.test")
    assert all("@" not in key for key in AccountRateLimit.objects.values_list("key", flat=True))


def test_rejected_compound_budget_does_not_consume_other_budgets():
    now = timezone.now()
    key1, key2 = sorted([opaque_key("test", "first"), opaque_key("test", "second")])
    assert consume_limits([(key2, 1, 60)], now=now)
    assert not consume_limits([(key1, 1, 60), (key2, 1, 60)], now=now)
    assert consume_limits([(key1, 1, 60)], now=now)


def test_limit_database_failure_cannot_queue_email(account):
    with patch("accounts.security.AccountRateLimit.objects.get_or_create", side_effect=OperationalError("synthetic database down")), \
            patch("accounts.views.send_password_reset_email_task.delay") as queue:
        with pytest.raises(OperationalError):
            APIClient().post(reverse("forgot-password"), {"email": account[0].email}, format="json")
    queue.assert_not_called()


def test_login_is_limited_per_identity_even_from_different_ips(account):
    user = account[0]
    for index in range(10):
        response = APIClient().post(reverse("login"), {"email": user.email, "password": "wrong"}, format="json", REMOTE_ADDR=f"127.1.0.{index + 1}")
        assert response.status_code == 400
    response = APIClient().post(reverse("login"), {"email": user.email.upper(), "password": "wrong"}, format="json", REMOTE_ADDR="127.1.0.99")
    assert response.status_code == 429


def test_auth_ip_budget_cannot_be_bypassed_by_changing_addresses_or_using_a_jwt(account):
    client = account[1]
    for index in range(20):
        response = client.post(reverse("forgot-password"), {"email": f"absent{index}@example.test"}, format="json")
        assert response.status_code == 200
    response = client.post(reverse("forgot-password"), {"email": "absent21@example.test"}, format="json")
    assert response.status_code == 429


def test_email_change_keeps_old_login_until_confirmed_and_link_is_one_use(account):
    user, _ = account
    change, queue = request_change(account)
    queue.assert_called_once_with(str(change.pk), str(change.nonce), lang="en")
    user.refresh_from_db()
    assert user.email == "original@example.test" and user.is_active
    client = APIClient()
    assert client.post(reverse("login"), {"email": change.new_email, "password": PASSWORD}, format="json").status_code == 400
    assert client.post(reverse("login"), {"email": user.email, "password": PASSWORD}, format="json").status_code == 200
    token = make_confirmation_token(change)
    assert client.get(reverse("confirm-email-change"), {"token": token}).status_code == 405
    assert Client().get(reverse("open-change-email"), {"token": token}).status_code == 200
    user.refresh_from_db()
    assert user.email == "original@example.test"
    response = client.post(reverse("confirm-email-change"), {"token": token}, format="json")
    assert response.status_code == 200
    assert client.post(reverse("confirm-email-change"), {"token": token}, format="json").status_code == 400
    assert not PendingEmailChange.objects.filter(user=user).exists()
    assert client.post(reverse("login"), {"email": change.new_email, "password": PASSWORD}, format="json").status_code == 200
    assert client.post(reverse("login"), {"email": "original@example.test", "password": PASSWORD}, format="json").status_code == 400


@pytest.mark.parametrize("reason", ["expired", "password", "email", "inactive", "deleted", "taken", "tampered", "purpose", "replaced"])
def test_invalid_or_stale_email_change_never_changes_identity(account, reason):
    user, _ = account
    change, _ = request_change(account)
    token = make_confirmation_token(change)
    if reason == "expired":
        PendingEmailChange.objects.filter(pk=change.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
    elif reason == "password":
        user.set_password("replacement-password-456")
        user.save(update_fields=["password"])
    elif reason == "email":
        user.email = "external-change@example.test"
        user.save(update_fields=["email"])
    elif reason == "inactive":
        user.is_active = False
        user.save(update_fields=["is_active"])
    elif reason == "deleted":
        user.delete()
    elif reason == "taken":
        User.objects.create_user(email=change.new_email, password=PASSWORD, is_active=True)
    elif reason == "tampered":
        token = token[:-1] + ("a" if token[-1] != "a" else "b")
    elif reason == "purpose":
        token = signing.dumps({"id": str(change.pk), "nonce": str(change.nonce)}, salt="another-purpose")
    elif reason == "replaced":
        replacement, _ = request_change(account, "second-new@example.test")
        assert replacement.nonce != change.nonce
    response = APIClient().post(reverse("confirm-email-change"), {"token": token}, format="json")
    assert response.status_code == 400
    if reason != "deleted":
        user.refresh_from_db()
        assert user.email != change.new_email


def test_browser_confirmation_requires_explicit_csrf_protected_post(account):
    user = account[0]
    change, _ = request_change(account)
    token = make_confirmation_token(change)
    browser = Client(enforce_csrf_checks=True)
    url = reverse("open-change-email") + "?lang=pl"
    page = browser.get(url, {"token": token, "lang": "pl"})
    assert page.status_code == 200
    assert page["Cache-Control"] == "no-store"
    assert page["Referrer-Policy"] == "no-referrer"
    assert "Potwierdź" in page.content.decode()
    assert browser.post(url, {"token": token}).status_code == 403
    user.refresh_from_db()
    assert user.email == "original@example.test"
    csrf = browser.cookies["csrftoken"].value
    assert browser.post(url, {"token": token, "csrfmiddlewaretoken": csrf}).status_code == 200
    user.refresh_from_db()
    assert user.email == change.new_email


def test_change_email_delivery_uses_new_address_and_ignores_stale_work(account, mailoutbox):
    change, _ = request_change(account)
    send_email_change_task.run(str(change.pk), str(change.nonce), lang="pl")
    assert len(mailoutbox) == 1
    assert mailoutbox[0].to == [change.new_email]
    assert mailoutbox[0].subject == "Potwierdź nowy adres e-mail"
    assert "/auth/open/change-email/?token=" in mailoutbox[0].body
    replacement, _ = request_change(account, "second-new@example.test")
    send_email_change_task.run(str(change.pk), str(change.nonce), lang="en")
    assert len(mailoutbox) == 1
    send_email_change_task.run(str(replacement.pk), str(replacement.nonce), lang="en")
    assert len(mailoutbox) == 2
    assert mailoutbox[-1].to == [replacement.new_email]


def test_failed_confirmation_delivery_keeps_original_identity(account):
    user, client = account
    with patch("accounts.views.send_email_change_task.delay", side_effect=RuntimeError("synthetic broker down")):
        response = client.post(reverse("change-email"), {"new_email": "new@example.test", "password": PASSWORD}, format="json")
    assert response.status_code == 503
    user.refresh_from_db()
    assert user.email == "original@example.test" and user.is_active


def test_email_change_cooldown_does_not_replace_an_already_sent_confirmation(account):
    change, _ = request_change(account)
    with patch("accounts.views.send_email_change_task.delay") as queue:
        response = account[1].post(reverse("change-email"), {
            "new_email": change.new_email, "password": PASSWORD,
        }, format="json")
    assert response.status_code == 429
    assert response["Retry-After"] == "60"
    queue.assert_not_called()
    unchanged = PendingEmailChange.objects.get(pk=change.pk)
    assert unchanged.nonce == change.nonce
    assert APIClient().post(reverse("confirm-email-change"), {
        "token": make_confirmation_token(change),
    }, format="json").status_code == 200


@pytest.mark.parametrize("language", settings.SUPPORTED_LANGS)
def test_confirmation_email_and_page_support_every_app_language(account, mailoutbox, language):
    from core.i18n import load_email_scope
    change, _ = request_change(account)
    bundle = load_email_scope("accounts.email_change", lang=language)
    send_email_change_task.run(str(change.pk), str(change.nonce), lang=language)
    assert mailoutbox[0].subject == bundle["subject"]
    if language != "en":
        assert bundle["subject"] != load_email_scope("accounts.email_change", lang="en")["subject"]
    page = Client().get(reverse("open-change-email"), {"token": make_confirmation_token(change), "lang": language})
    assert page.status_code == 200
    assert f'lang="{language}"' in page.content.decode()
    assert f'dir="{"rtl" if language == "ar" else "ltr"}"' in page.content.decode()
    assert "\ufffd" not in page.content.decode()
