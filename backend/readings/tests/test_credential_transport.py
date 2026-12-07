"""Reject URL secrets without breaking deployed JSON firmware or header clients."""
from unittest.mock import patch
from urllib.parse import urlencode

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework.throttling import SimpleRateThrottle

from locations.models import Location
from plant_instances.models import PlantInstance
from readings.models import AccountSecret, PumpTask, Reading, ReadingDevice

pytestmark = pytest.mark.django_db
SECRET = "synthetic-url-transport-secret"


@pytest.fixture
def device():
    user = get_user_model().objects.create_user(email="transport@example.test", password="synthetic", is_active=True)
    location = Location.objects.create(user=user, name="Synthetic room", category="indoor")
    plant = PlantInstance.objects.create(user=user, location=location, display_name="Synthetic fern")
    instance = ReadingDevice.objects.create(user=user, plant=plant, device_name="Synthetic board", pump_included=True)
    AccountSecret.objects.create(user=user, secret=SECRET)
    return instance


def headers(device):
    return {"HTTP_X_FLOVERS_ACCOUNT_SECRET": SECRET, "HTTP_X_FLOVERS_DEVICE_KEY": device.device_key}


@pytest.mark.parametrize("parameter", ["secret", "device_token"])
@pytest.mark.parametrize("route", ["feed", "ingest", "pump-next-task", "pump-auto-claim", "pump-complete"])
def test_url_secrets_are_rejected_despite_valid_header_or_body_credentials(device, parameter, route):
    query = urlencode({parameter: SECRET, "device_key": device.device_key})
    url = reverse(route) + "?" + query
    client = APIClient()
    task = PumpTask.objects.create(device=device, status="pending")
    data = {"secret": SECRET, "device_key": device.device_key, "metrics": {"temperature": 22}, "task_id": task.pk}
    with patch("readings.device_auth.AccountSecret.objects.select_related") as lookup:
        response = client.get(url, **headers(device)) if route == "feed" else client.post(url, data, format="json")
    assert response.status_code == 400
    lookup.assert_not_called()
    assert SECRET not in str(response.data)
    assert not Reading.objects.filter(device=device).exists()
    task.refresh_from_db()
    assert task.status == "pending"


@pytest.mark.parametrize("suffix", ["?secret=", "?secret=x&secret=", "?%73ecret=x", "?device_token="])
def test_blank_repeated_and_encoded_url_secrets_cannot_bypass_rejection(device, suffix):
    response = APIClient().get(reverse("feed") + suffix, **headers(device))
    assert response.status_code == 400


def test_old_query_only_client_fails_and_header_client_still_reads(device):
    client = APIClient()
    response = client.get(reverse("feed"), {"secret": SECRET, "device_key": device.device_key})
    assert response.status_code == 400
    response = client.get(reverse("feed"), {"device_id": device.pk}, **headers(device))
    assert response.status_code == 200
    assert response.data["device"]["id"] == device.pk


def test_header_feed_responses_and_errors_must_not_be_stored_by_shared_caches(device):
    client = APIClient()
    response = client.get(reverse("feed"), **headers(device))
    assert response.status_code == 200
    assert "private" in response["Cache-Control"]
    assert "no-store" in response["Cache-Control"]
    response = client.get(reverse("feed"), {"secret": SECRET}, **headers(device))
    assert response.status_code == 400
    assert "no-store" in response["Cache-Control"]


@pytest.mark.parametrize("disabled", ["account", "device"])
def test_header_authentication_does_not_restore_access_for_disabled_owners_or_devices(device, disabled):
    if disabled == "account":
        get_user_model().objects.filter(pk=device.user_id).update(is_active=False)
    else:
        ReadingDevice.objects.filter(pk=device.pk).update(is_active=False)
    response = APIClient().get(reverse("feed"), **headers(device))
    assert response.status_code == 403


@pytest.mark.parametrize("credentials", [
    {"HTTP_X_FLOVERS_ACCOUNT_SECRET": "wrong"},
    {"HTTP_X_FLOVERS_ACCOUNT_SECRET": ""},
    {"HTTP_X_FLOVERS_ACCOUNT_SECRET": None},
    {"HTTP_X_FLOVERS_DEVICE_KEY": "wrong"},
    {"HTTP_X_FLOVERS_DEVICE_KEY": ""},
    {"HTTP_X_FLOVERS_DEVICE_KEY": None},
])
def test_invalid_or_incomplete_headers_do_not_fall_back_to_valid_json(device, credentials):
    values = {**headers(device), **credentials}
    values = {key: value for key, value in values.items() if value is not None}
    response = APIClient().post(reverse("ingest"), {
        "secret": SECRET, "device_key": device.device_key, "metrics": {"temperature": 22},
    }, format="json", **values)
    assert response.status_code == 403
    assert not Reading.objects.filter(device=device).exists()


@pytest.mark.parametrize("transport", ["json", "headers", "matching-duplicates"])
def test_deployed_json_firmware_and_new_header_posts_are_supported(device, transport):
    body = {"metrics": {"temperature": 22}}
    if transport != "headers":
        body.update(secret=SECRET, device_key=device.device_key)
    values = {} if transport == "json" else headers(device)
    response = APIClient().post(reverse("ingest"), body, format="json", **values)
    assert response.status_code == 202
    assert Reading.objects.get(device=device).temperature == 22


def test_header_feed_authentication_remains_bound_to_the_requested_device(device):
    response = APIClient().get(reverse("feed"), {"device_id": device.pk + 100}, **headers(device))
    assert response.status_code == 404
    response = APIClient().get(reverse("feed"), {"device_key": "OTHER"}, **headers(device))
    assert response.status_code == 403


def test_bad_url_auth_cannot_spend_the_authenticated_devices_feed_quota(device):
    cache.clear()
    client = APIClient()
    with patch.dict(SimpleRateThrottle.THROTTLE_RATES, {"feed_per_device": "1/hour"}):
        for _ in range(3):
            assert client.get(reverse("feed"), {"secret": SECRET}, **headers(device)).status_code == 400
        assert client.get(reverse("feed"), **headers(device)).status_code == 200
        assert client.get(reverse("feed"), **headers(device)).status_code == 429


def test_missing_get_header_instructions_are_localized_without_echoing_credentials(device):
    response = APIClient().get(reverse("feed"), {"device_key": device.device_key}, HTTP_ACCEPT_LANGUAGE="pl")
    assert response.status_code == 400
    assert response.json()["detail"] == "Dla starszych urządzeń wyślij dane w nagłówkach X-Flovers-Account-Secret i X-Flovers-Device-Key."
