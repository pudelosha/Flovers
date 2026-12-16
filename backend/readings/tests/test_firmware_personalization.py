"""Synthetic owner email -> board identity -> actual pairing/configuration APIs."""
import base64
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
from zipfile import ZipFile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.contrib.auth import get_user_model
from django.core import mail
from django.db import connection, connections
from django.test import override_settings
from django.urls import reverse
import pytest
from rest_framework.test import APIClient

from readings.firmware_bundle import build_firmware_bundle
from readings.firmware_personalization import personalization_cipher
from readings.models import PhysicalDevice, ReadingDevice
from readings.pairing_labels import original_label
from readings.tests.test_stage3_integrity import device
from readings.tests.test_pairing_labels import label

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("firmware_settings")]


@pytest.fixture
def firmware_settings(settings):
    settings.SITE_URL = "https://api.example.test"
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"


def unpack(bundle):
    with ZipFile(BytesIO(bundle)) as archive:
        header = archive.read("flovers_universal/FloversPersonalization.h").decode()
        text = next(line for line in header.splitlines() if line.startswith("#define FLOVERS_PERSONALIZED_IDENTITY "))
        return json.loads(json.loads(text.split(" ", 2)[2])), set(archive.namelist())


def test_email_is_ready_to_upload_with_enrolled_identity_and_printable_qr(device):
    owner = APIClient(); owner.force_authenticate(device.user)
    before = (device.desired_config_version, device.automatic_pump_launch, device.pump_safety_until)
    response = owner.post(reverse("reading-device-send-code-email", args=[device.pk]))
    assert response.status_code == 200 and len(mail.outbox) == 1
    identity, files = unpack(mail.outbox[0].attachments[0].content)
    assert {"device-qr.png", "UPLOAD.md", "build.json"} <= files
    assert (identity["device_id"], identity["device_key"]) == (device.pk, device.device_key)
    physical = PhysicalDevice.objects.get(personalization_device=device)
    private = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(identity["seed"]))
    assert base64.b64encode(private.public_key().public_bytes_raw()).decode() == physical.bootstrap_public_key
    assert json.loads(original_label(physical))["pop"] == identity["pop"]
    assert physical.identity_source == "diy" and physical.logical_device_id is None
    assert physical.manufacturing_batch_id is None
    assert identity["seed"] not in physical.personalization_ciphertext
    assert identity["pop"] not in physical.personalization_ciphertext
    assert all(value not in mail.outbox[0].body for value in (identity["seed"], identity["pop"], device.device_key))
    with ZipFile(BytesIO(mail.outbox[0].attachments[0].content)) as archive:
        sketch = archive.read("flovers_universal/flovers_universal.ino").decode()
        assert '#include "FloversPersonalization.h"' in sketch
        assert "stage3-test-secret" not in sketch
        assert 'const char* secret = "";' in sketch
    assert not {"password", "ssid", "secret", "device_token"} & identity.keys()
    device.refresh_from_db()
    assert (device.desired_config_version, device.automatic_pump_launch, device.pump_safety_until) == before


def test_download_and_email_reuse_the_same_identity_without_rotating_a_paired_board(device):
    initial = build_firmware_bundle(device)
    physical = PhysicalDevice.objects.get(personalization_device=device)
    physical.logical_device = device; physical.binding_generation = 3
    physical.save(update_fields=["logical_device", "binding_generation"])
    assert build_firmware_bundle(device) == initial == build_firmware_bundle(device)
    assert PhysicalDevice.objects.count() == 1
    physical.refresh_from_db(); assert physical.binding_generation == 3


def test_initialization_secrets_are_absent_from_status_device_api_and_inventory(device):
    identity, _ = unpack(build_firmware_bundle(device))
    api = APIClient(); api.force_authenticate(device.user)
    from readings.manufacturing import inventory_csv
    responses = [api.get(reverse("reading-device-detail", args=[device.pk])),
                 api.get(reverse("iot-device-identity", args=[device.pk]))]
    assert all(response.status_code == 200 for response in responses)
    text = " ".join(json.dumps(response.data) for response in responses)
    text += inventory_csv(PhysicalDevice.objects.all())
    assert identity["seed"] not in text and identity["pop"] not in text
    assert "personalization_ciphertext" not in text


def test_personalized_firmware_completes_actual_pairing_and_fetches_runtime_settings(device):
    identity, _ = unpack(build_firmware_bundle(device))
    owner = APIClient(); owner.force_authenticate(device.user)
    started = owner.post(reverse("iot-pairing-start"), {"device_id": device.pk, "hardware_id": identity["hardware_id"]}, format="json")
    assert started.status_code == 201
    private = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(identity["seed"]))
    proof = base64.b64decode(started.data["proof_payload"])
    completed = APIClient().post(reverse("iot-pairing-complete"), {
        "session_id": started.data["session_id"], "claim": started.data["claim"],
        "signature": base64.b64encode(private.sign(proof)).decode(),
    }, format="json")
    assert completed.status_code == 201, completed.data
    assert completed.data["device_key"] == device.device_key
    assert completed.data["configuration"]["automatic_watering"] is False
    board = APIClient(); board.credentials(HTTP_X_FLOVERS_DEVICE_TOKEN=completed.data["device_token"])
    from readings.provisioning import config_digest, runtime_config
    changed = owner.patch(reverse("reading-device-detail", args=[device.pk]), {
        "interval_minutes": 17, "pump_duration_seconds": 43,
    }, format="json")
    assert changed.status_code == 200, changed.data
    device.refresh_from_db()
    response = board.post(reverse("iot-configuration"), {}, format="json")
    assert response.status_code == 200, response.data
    assert response.data["configuration"] == runtime_config(device)
    assert response.data["config_digest"] == config_digest(device)
    assert response.data["configuration"]["reading_interval_minutes"] == 17
    assert response.data["configuration"]["pump_duration_seconds"] == 43
    acknowledged = board.post(reverse("iot-configuration-ack"), {
        "version": device.desired_config_version, "config_digest": response.data["config_digest"],
        "applied": True, "firmware_version": "synthetic-diy-1",
    }, format="json")
    assert acknowledged.status_code == 200
    status = owner.get(reverse("iot-device-identity", args=[device.pk]))
    assert status.data["synchronization"] == "applied"
    assert status.data["desired_config_version"] == status.data["applied_config_version"]


@pytest.mark.parametrize("other_owner", [False, True])
def test_even_possession_of_personalized_qr_cannot_claim_a_different_device(device, other_owner):
    identity, _ = unpack(build_firmware_bundle(device))
    user = get_user_model().objects.create_user(email="other-diy@example.test", password="synthetic-test-password") if other_owner else device.user
    from plant_instances.models import PlantInstance
    from locations.models import Location
    location = Location.objects.create(user=user, name="Synthetic second room", category="indoor")
    plant = PlantInstance.objects.create(user=user, location=location, display_name="Synthetic second plant")
    other = ReadingDevice.objects.create(user=user, plant=plant, device_name="Second")
    api = APIClient(); api.force_authenticate(user)
    assert api.post(reverse("iot-pairing-start"), {"device_id": other.pk, "hardware_id": identity["hardware_id"]}, format="json").status_code == 404


@pytest.mark.parametrize("change", ["corrupt", "wrong-device", "wrong-key", "wrong-seed", "wrong-pop", "wrong-hardware", "seed-whitespace"])
def test_corrupt_or_mismatched_personalization_fails_closed_without_replacement(device, change):
    identity, _ = unpack(build_firmware_bundle(device))
    physical = PhysicalDevice.objects.get(personalization_device=device)
    if change == "corrupt":
        physical.personalization_ciphertext = "corrupt"
    else:
        key, value = {"wrong-device": ("device_id", device.pk + 1), "wrong-key": ("device_key", "WRONGKEY"),
                      "wrong-seed": ("seed", "12" * 32), "wrong-pop": ("pop", "x" * 43),
                      "wrong-hardware": ("hardware_id", "DIY-WRONG"),
                      "seed-whitespace": ("seed", identity["seed"] + " ")}[change]
        identity[key] = value
        physical.personalization_ciphertext = personalization_cipher().encrypt(json.dumps(identity).encode()).decode()
    physical.save(update_fields=["personalization_ciphertext"])
    api = APIClient(); api.force_authenticate(device.user)
    assert api.post(reverse("reading-device-code-text", args=[device.pk])).status_code == 503
    assert PhysicalDevice.objects.count() == 1


def test_deleted_device_cannot_release_its_diy_identity_to_a_new_owner(device):
    identity, _ = unpack(build_firmware_bundle(device))
    user = device.user; plant = device.plant
    device.delete()
    physical = PhysicalDevice.objects.get(hardware_id=identity["hardware_id"])
    assert physical.personalization_device_id is None
    new = ReadingDevice.objects.create(user=user, plant=plant, device_name="New device")
    api = APIClient(); api.force_authenticate(user)
    assert api.post(reverse("iot-pairing-start"), {"device_id": new.pk, "hardware_id": identity["hardware_id"]}, format="json").status_code == 404


def test_secret_key_rotation_can_read_the_same_personalized_bundle(device, settings):
    initial = build_firmware_bundle(device); old = settings.SECRET_KEY
    with override_settings(SECRET_KEY="new-synthetic-test-key", SECRET_KEY_FALLBACKS=[old]):
        assert build_firmware_bundle(device) == initial


def test_disabled_identity_is_not_silently_regenerated(device):
    build_firmware_bundle(device)
    PhysicalDevice.objects.filter(personalization_device=device).update(disabled=True)
    api = APIClient(); api.force_authenticate(device.user)
    assert api.post(reverse("reading-device-code-text", args=[device.pk])).status_code == 409
    assert PhysicalDevice.objects.count() == 1


def test_factory_board_delivery_keeps_its_original_identity_and_never_personalizes_it(device, label):
    physical, _, _ = label
    before = (physical.bootstrap_public_key, physical.provisioning_pop_digest, physical.binding_generation)
    with ZipFile(BytesIO(build_firmware_bundle(device))) as archive:
        assert "flovers_universal/FloversPersonalization.h" not in archive.namelist()
    physical.refresh_from_db()
    assert before == (physical.bootstrap_public_key, physical.provisioning_pop_digest, physical.binding_generation)
    assert physical.identity_source == "factory"
    assert physical.personalization_device_id is None and not physical.personalization_ciphertext
    assert PhysicalDevice.objects.count() == 1


def test_disabled_factory_board_cannot_generate_an_alternative_diy_identity(device, label):
    physical, _, api = label
    physical.disabled = True; physical.save(update_fields=["disabled"])
    assert api.post(reverse("reading-device-code-text", args=[device.pk])).status_code == 409
    assert PhysicalDevice.objects.count() == 1
    physical.refresh_from_db(); assert not physical.personalization_ciphertext


def test_email_failure_can_be_retried_without_replacing_the_initialization_record(device):
    from unittest.mock import patch
    api = APIClient(); api.force_authenticate(device.user)
    url = reverse("reading-device-send-code-email", args=[device.pk])
    with patch("readings.views.send_device_code_email", return_value=False) as send:
        assert api.post(url).status_code == 503
        initial = send.call_args.kwargs["bundle"]
    assert api.post(url).status_code == 200
    assert mail.outbox[0].attachments[0].content == initial
    assert PhysicalDevice.objects.count() == 1


def test_reservation_is_rechecked_when_completing_a_pairing(device):
    identity, _ = unpack(build_firmware_bundle(device))
    owner = APIClient(); owner.force_authenticate(device.user)
    started = owner.post(reverse("iot-pairing-start"), {"device_id": device.pk, "hardware_id": identity["hardware_id"]}, format="json")
    assert started.status_code == 201
    signature = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(identity["seed"])).sign(base64.b64decode(started.data["proof_payload"]))
    PhysicalDevice.objects.filter(personalization_device=device).update(personalization_device=None)
    result = APIClient().post(reverse("iot-pairing-complete"), {
        "session_id": started.data["session_id"], "claim": started.data["claim"],
        "signature": base64.b64encode(signature).decode(),
    }, format="json")
    assert result.status_code == 403
    physical = PhysicalDevice.objects.get(hardware_id=identity["hardware_id"])
    assert physical.logical_device_id is None and not physical.credentials.exists()


@pytest.mark.django_db(transaction=True)
def test_parallel_email_requests_reserve_one_identity(device):
    if connection.vendor != "postgresql":
        pytest.skip("Concurrent row locks require PostgreSQL")
    def request_bundle(_):
        try:
            return build_firmware_bundle(ReadingDevice.objects.get(pk=device.pk))
        finally:
            connections.close_all()
    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = list(pool.map(request_bundle, range(2)))
    assert first == second and PhysicalDevice.objects.count() == 1
