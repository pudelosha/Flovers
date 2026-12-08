"""Synthetic recipients and mocked mail only; no external delivery providers."""
from datetime import timedelta
import json
from unittest.mock import patch

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import OperationalError
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AccountRateLimit
from accounts.security import opaque_key, reserve_account_email
from profiles.models import SupportMessage
from profiles.public_support import reserve_public_support_message

pytestmark = pytest.mark.django_db


def submit(client=None, *, email="sender@example.test", ip="192.0.2.1", **changes):
    payload = {"email": email, "subject": "Synthetic question", "message": "Isolated support test", **changes}
    return (client or APIClient()).post(reverse("profile-support-public-contact"), payload,
                                        format="json", REMOTE_ADDR=ip)


@pytest.mark.parametrize("copy", [None, False, True, "true", {"to": "victim@example.test"}])
def test_unverified_copy_flags_and_destinations_never_receive_mail(copy):
    payload = {"copy_to_user": copy} if copy is not None else {}
    with patch("profiles.views_support.send_templated_email") as send:
        response = submit(to_email="victim@example.test", cc=["victim@example.test"],
                          bcc=["victim@example.test"], **payload)
    assert response.status_code == 200
    assert send.call_count == 1
    assert send.call_args.kwargs["to_email"] == settings.SUPPORT_INBOX_EMAIL
    assert send.call_args.kwargs["reply_to"] == ["sender@example.test"]
    assert SupportMessage.objects.get().copy_to_user is False


def test_bearer_header_does_not_turn_public_contact_into_an_authenticated_copy():
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION="Bearer not-a-real-token")
    with patch("profiles.views_support.send_templated_email") as send:
        response = submit(client, copy_to_user=True)
    assert response.status_code == 200 and send.call_count == 1
    assert SupportMessage.objects.get().user_id is None


def test_changing_ips_and_clearing_worker_cache_does_not_reset_sender_allowance():
    with patch("profiles.views_support.send_templated_email") as send:
        responses = []
        for index in range(12):
            cache.clear()  # equivalent to switching/restarting a LocMem throttle cache
            email = "Sender@EXAMPLE.test" if index % 2 else "sender@example.test"
            responses.append(submit(email=email, ip=f"192.0.2.{index+1}", copy_to_user=True))
    assert [r.status_code for r in responses] == [200]*5 + [429]*7
    assert send.call_count == SupportMessage.objects.count() == 5
    assert all(call.kwargs["to_email"] == settings.SUPPORT_INBOX_EMAIL for call in send.call_args_list)
    assert responses[-1]["Retry-After"] == "3600"


def test_changing_sender_addresses_and_worker_caches_does_not_reset_ip_allowance():
    with patch("profiles.views_support.send_templated_email") as send:
        statuses = []
        for index in range(6):
            cache.clear()
            statuses.append(submit(email=f"sender-{index}@example.test").status_code)
    assert statuses == [200]*5 + [429]
    assert send.call_count == SupportMessage.objects.count() == 5


def test_public_inbox_hourly_allowance_limits_distributed_submissions():
    with patch("profiles.views_support.send_templated_email") as send:
        statuses = [submit(email=f"sender-{i}@example.test", ip=f"192.0.2.{i+1}").status_code for i in range(51)]
    assert statuses == [200]*50 + [429]
    assert send.call_count == SupportMessage.objects.count() == 50


def test_public_inbox_daily_allowance_survives_hour_rollovers():
    now = timezone.now()
    for hour in range(4):
        with patch("accounts.security.timezone.now", return_value=now+timedelta(seconds=3601*hour)):
            assert all(reserve_public_support_message(f"sender-{hour}-{i}@example.test") for i in range(50))
    with patch("accounts.security.timezone.now", return_value=now+timedelta(hours=5)):
        assert reserve_public_support_message("over-budget@example.test") is False
    with patch("accounts.security.timezone.now", return_value=now+timedelta(days=1, seconds=1)):
        assert reserve_public_support_message("after-reset@example.test") is True


def test_sender_daily_allowance_and_hourly_recovery():
    now = timezone.now()
    for hour in range(2):
        with patch("accounts.security.timezone.now", return_value=now+timedelta(seconds=3601*hour)):
            assert all(reserve_public_support_message("sender@example.test") for _ in range(5))
            assert reserve_public_support_message("sender@example.test") is False
    with patch("accounts.security.timezone.now", return_value=now+timedelta(hours=3)):
        assert reserve_public_support_message("sender@example.test") is False
    with patch("accounts.security.timezone.now", return_value=now+timedelta(days=1, seconds=1)):
        assert reserve_public_support_message("sender@example.test") is True


def test_ip_daily_allowance_and_reset():
    now = timezone.now()
    with patch("profiles.views_support.send_templated_email") as send:
        for hour in range(4):
            with patch("accounts.security.timezone.now", return_value=now+timedelta(seconds=3601*hour)):
                assert all(submit(email=f"sender-{hour}-{i}@example.test").status_code == 200 for i in range(5))
        with patch("accounts.security.timezone.now", return_value=now+timedelta(hours=5)):
            assert submit(email="over-budget@example.test").status_code == 429
        with patch("accounts.security.timezone.now", return_value=now+timedelta(days=1, seconds=1)):
            assert submit(email="after-reset@example.test").status_code == 200
    assert send.call_count == 21


def test_sender_denial_does_not_spend_remaining_global_allowance():
    assert all(reserve_public_support_message("blocked@example.test") for _ in range(5))
    assert reserve_public_support_message("blocked@example.test") is False
    assert all(reserve_public_support_message(f"other-{i}@example.test") for i in range(45))
    assert reserve_public_support_message("global-exhausted@example.test") is False


def test_invalid_and_honeypot_forms_do_not_reserve_inbox_delivery():
    with patch("profiles.views_support.send_templated_email") as send:
        assert submit(email="invalid").status_code == 400
        assert submit(website="https://honeypot.invalid").status_code == 200
    send.assert_not_called()
    assert not SupportMessage.objects.exists()
    assert not AccountRateLimit.objects.filter(key=opaque_key("public-support-global-hour", "inbox")).exists()


@pytest.mark.parametrize("phase", ["ip", "delivery"])
def test_limiter_database_failures_fail_closed_with_service_unavailable(phase):
    results = [OperationalError("synthetic storage failure")] if phase == "ip" else [True, OperationalError("synthetic storage failure")]
    with patch("profiles.public_support.consume_limits", side_effect=results), patch("profiles.views_support.send_templated_email") as send:
        response = submit(copy_to_user=True)
    assert response.status_code == 503
    assert response.json()["detail"] == "Could not send your message. Please try again later."
    assert not SupportMessage.objects.exists()
    send.assert_not_called()


def test_failed_smtp_delivery_still_spends_the_sender_allowance():
    with patch("profiles.views_support.send_templated_email", side_effect=OSError("synthetic mail failure")) as send:
        statuses = [submit(ip=f"192.0.2.{i+1}").status_code for i in range(6)]
    assert statuses == [503]*5 + [429]
    assert send.call_count == SupportMessage.objects.count() == 5


def test_public_support_budget_cannot_consume_account_recovery_allowance():
    with patch("profiles.views_support.send_templated_email"):
        assert submit().status_code == 200
    assert reserve_account_email("sender@example.test") is True


def test_authenticated_support_copy_still_uses_only_the_account_address():
    user = get_user_model().objects.create_user(email="verified@example.test", password="Synthetic-strong-password!", is_active=True)
    client = APIClient(); client.force_authenticate(user)
    with patch("profiles.views_support.send_templated_email") as send:
        response = client.post(reverse("profile-support-contact"), {"subject": "Question", "message": "Help",
            "copy_to_user": True, "email": "victim@example.test", "to_email": "victim@example.test"}, format="json")
    assert response.status_code == 200
    assert [call.kwargs["to_email"] for call in send.call_args_list] == [settings.SUPPORT_INBOX_EMAIL, user.email]


@pytest.mark.parametrize("language", settings.SUPPORTED_LANGS)
def test_rate_limit_response_is_localized_without_changing_status_or_retry(language):
    messages = json.loads((settings.BASE_DIR/"i18n/locales"/language/"api/messages.json").read_text(encoding="utf-8"))
    with patch("profiles.public_support.consume_limits", return_value=False), patch("profiles.views_support.send_templated_email") as send:
        response = APIClient().post(reverse("profile-support-public-contact"), {}, format="json", HTTP_ACCEPT_LANGUAGE=language)
    assert response.status_code == 429 and response["Retry-After"] == "3600"
    assert response.json()["detail"] == messages["Too many messages. Please try again later."]
    send.assert_not_called()
