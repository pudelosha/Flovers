from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile
from unittest.mock import patch

import pytest
from django.core import mail
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from readings.emails import send_device_code_email
from readings.firmware_bundle import build_firmware_bundle, FirmwareUnavailable, FILENAME
from readings.models import AccountSecret
from readings.tests.test_stage3_integrity import device
from readings.universal_codegen import generate_universal_firmware


@override_settings(SITE_URL="https://api.example.test")
def test_bundle_contains_the_actual_complete_universal_pump_build_and_pinned_dependencies():
    bundle = build_firmware_bundle()
    assert bundle == build_firmware_bundle()
    with ZipFile(BytesIO(bundle)) as archive:
        assert archive.testzip() is None
        for name, content in generate_universal_firmware(base_url="https://api.example.test", pump_included=True).items():
            assert archive.read("flovers_universal/" + name).decode() == content
        lock = json.loads((Path(__file__).resolve().parents[3] / "firmware/ci/toolchain.lock.json").read_text())
        build = json.loads(archive.read("build.json"))
        assert build["board"] == lock["board"]["fqbn"].replace("PartitionScheme=default", "PartitionScheme=huge_app")
        assert build["esp32_core"] == lock["board"]["platform"]["version"]
        assert build["libraries"] == {item["name"]: item["version"] for item in lock["libraries"]}
        instructions = archive.read("UPLOAD.md").decode()
        assert "No factory utility, separate NVS image or operator registration is needed" in instructions
        assert "Factory/batch boards without a personalized header" in instructions
        assert len(archive.namelist()) == 5


@pytest.mark.parametrize("origin", ["http://api.example.test", "https://example.test/?secret=hidden", "https://user:pass@example.test"])
def test_bundle_rejects_unsafe_origin(origin):
    with override_settings(SITE_URL=origin), pytest.raises(FirmwareUnavailable):
        build_firmware_bundle()


@pytest.mark.django_db
@override_settings(SITE_URL="https://api.example.test", EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_real_email_attaches_the_downloaded_bundle_without_account_credentials(device):
    api = APIClient(); api.force_authenticate(device.user)
    secret_count = AccountSecret.objects.count()
    downloaded = api.post(reverse("reading-device-code-text", args=[device.pk]))
    assert downloaded.status_code == 200
    assert downloaded["Content-Disposition"] == f'attachment; filename="{FILENAME}"'
    assert downloaded["Cache-Control"] == "no-store"
    assert AccountSecret.objects.count() == secret_count
    assert send_device_code_email(user=device.user, device=device, bundle=downloaded.content)
    attachment = mail.outbox[-1].attachments[0]
    assert attachment.filename == FILENAME
    assert attachment.mimetype == "application/zip"
    assert attachment.content == downloaded.content
    assert device.device_key not in mail.outbox[-1].body
    with ZipFile(BytesIO(attachment.content)) as archive:
        assert not any("private" in name or "nvs.csv" in name for name in archive.namelist())


@pytest.mark.django_db
@override_settings(SITE_URL="https://api.example.test")
def test_delivery_requires_the_owner_and_reports_email_failure(device):
    url = reverse("reading-device-code-text", args=[device.pk])
    assert APIClient().post(url).status_code == 401
    api = APIClient(); api.force_authenticate(device.user)
    with patch("readings.views.send_device_code_email", return_value=False):
        response = api.post(reverse("reading-device-send-code-email", args=[device.pk]))
    assert response.status_code == 503


@pytest.mark.django_db
@override_settings(SITE_URL="https://api.example.test")
def test_another_account_cannot_download_or_email_a_devices_bundle(device):
    from django.contrib.auth import get_user_model
    stranger = get_user_model().objects.create_user(email="stranger@example.test", password="test-only-password")
    api = APIClient(); api.force_authenticate(stranger)
    with patch("readings.views.send_device_code_email") as send:
        for action in ("code-text", "send-code-email"):
            assert api.post(reverse("reading-device-" + action, args=[device.pk])).status_code == 404
    send.assert_not_called()
