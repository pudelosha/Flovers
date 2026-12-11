from io import BytesIO, StringIO
import base64
import hashlib
import json
from zipfile import ZipFile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from django.urls import reverse
from PIL import Image
import pytest
import qrcode
from rest_framework.test import APIClient

from readings.models import PhysicalDevice, DeviceCredential
from readings.pairing_labels import canonical_label, original_label, retain_label
from readings.tests.test_stage3_integrity import device

pytestmark = pytest.mark.django_db

@pytest.fixture
def label(device):
    qr = {'version': 1, 'type': 'flovers-device', 'hardware_id': 'SYNTHETIC_000001',
          'name': 'FLOVERS_C_000001', 'transport': 'ble', 'pop': 'P' * 43}
    # The BLE suffix is always the final eight hardware-ID characters.
    qr['name'] = 'FLOVERS_' + qr['hardware_id'][-8:]
    physical = PhysicalDevice.objects.create(hardware_id=qr['hardware_id'],
        bootstrap_public_key=base64.b64encode(Ed25519PrivateKey.generate().public_key().public_bytes_raw()).decode(),
        provisioning_pop_digest=hashlib.sha256(qr['pop'].encode()).hexdigest(),
        hardware_profile='esp32-c3-flovers-v1', hardware_revision='1', logical_device=device)
    DeviceCredential.objects.create(physical_device=physical, binding_generation=0, token_digest='a' * 64)
    api = APIClient(); api.force_authenticate(device.user)
    return physical, qr, api


def test_original_is_encrypted_and_repeated_retention_never_changes_identity(device, label):
    physical, qr, api = label
    url = reverse('iot-pairing-label', args=[device.pk])
    before = (physical.bootstrap_public_key, physical.provisioning_pop_digest, physical.binding_generation)
    assert api.post(url, qr, format='json').status_code == 204
    physical.refresh_from_db(); encrypted = physical.pairing_label_ciphertext
    assert qr['pop'] not in encrypted and qr['hardware_id'] not in encrypted
    assert json.loads(original_label(physical)) == qr
    assert api.post(url, qr, format='json').status_code == 204
    physical.refresh_from_db()
    assert physical.pairing_label_ciphertext == encrypted
    assert before == (physical.bootstrap_public_key, physical.provisioning_pop_digest, physical.binding_generation)


@pytest.mark.parametrize('bad', [{'pop': 'W' * 43}, {'hardware_id': 'OTHER_000001'}, {'name': 'Wrong'}, {'seed': 'never-accepted'}, {'version': True}])
def test_invalid_or_different_board_labels_are_rejected_without_echoing_secrets(device, label, bad):
    physical, qr, api = label
    response = api.post(reverse('iot-pairing-label', args=[device.pk]), {**qr, **bad}, format='json')
    assert response.status_code == 400
    assert qr['pop'] not in json.dumps(response.data)
    physical.refresh_from_db(); assert not physical.pairing_label_ciphertext


def test_label_endpoint_requires_bound_device_owner_and_active_credential(device, label):
    physical, qr, api = label
    url = reverse('iot-pairing-label', args=[device.pk])
    assert APIClient().post(url, qr, format='json').status_code == 401
    stranger = get_user_model().objects.create_user(email='stranger@labels.test', password='synthetic-password')
    other = APIClient(); other.force_authenticate(stranger)
    assert other.post(url, qr, format='json').status_code == 404
    physical.credentials.all().delete()
    assert api.post(url, qr, format='json').status_code == 404


@override_settings(SITE_URL='https://api.example.test')
def test_zip_has_original_printable_png_and_email_uses_identical_bytes(device, label):
    physical, qr, api = label
    retain_label(physical, qr)
    response = api.post(reverse('reading-device-code-text', args=[device.pk]))
    assert response.status_code == 200 and response['Cache-Control'] == 'no-store'
    with ZipFile(BytesIO(response.content)) as archive:
        image = Image.open(BytesIO(archive.read('device-qr.png')))
        assert image.mode == 'RGB' and image.info['dpi'][0] == pytest.approx(300, abs=1)
        # Verify the exported image's complete modules and quiet zone encode the
        # ORIGINAL payload. No crop, decorative overlay, replacement PoP or ID.
        expected = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=12, border=4)
        expected.add_data(canonical_label(physical, qr), optimize=0); expected.make(fit=True)
        matrix = expected.get_matrix()
        assert image.width == image.height == len(matrix) * 12
        for y, row in enumerate(matrix):
            for x, dark in enumerate(row):
                assert image.getpixel((x * 12 + 6, y * 12 + 6)) == ((0, 0, 0) if dark else (255, 255, 255))
        assert physical.hardware_id in archive.read('DEVICE_LABEL.txt').decode()
    from unittest.mock import patch
    with patch('readings.views.send_device_code_email', return_value=True) as send:
        assert api.post(reverse('reading-device-send-code-email', args=[device.pk])).status_code == 200
    assert send.call_args.kwargs['bundle'] == response.content


@override_settings(SITE_URL='https://api.example.test')
def test_missing_label_explains_recovery_without_minting_new_identity(device, label):
    physical, qr, api = label
    response = api.post(reverse('reading-device-code-text', args=[device.pk]))
    with ZipFile(BytesIO(response.content)) as archive:
        assert 'device-qr.png' not in archive.namelist()
        assert 'No substitute QR was generated' in archive.read('DEVICE_LABEL.txt').decode()
    physical.refresh_from_db(); assert not physical.pairing_label_ciphertext


@override_settings(SITE_URL='https://api.example.test')
def test_corrupt_encrypted_label_fails_closed_instead_of_sending_wrong_qr(device, label):
    physical, qr, api = label
    physical.pairing_label_ciphertext = 'corrupt'; physical.save(update_fields=['pairing_label_ciphertext'])
    assert api.post(reverse('reading-device-code-text', args=[device.pk])).status_code == 503
    assert api.post(reverse('reading-device-send-code-email', args=[device.pk])).status_code == 503


def test_planned_secret_key_rotation_can_read_existing_labels(label):
    physical, qr, _ = label
    old = settings.SECRET_KEY
    retain_label(physical, qr)
    with override_settings(SECRET_KEY='new-synthetic-encryption-master-key', SECRET_KEY_FALLBACKS=[old]):
        assert json.loads(original_label(physical)) == qr


def test_operator_import_validates_original_json_without_importing_signing_seed(label, tmp_path):
    physical, qr, _ = label
    path = tmp_path / 'device-qr.json'; path.write_text(json.dumps(qr))
    output = StringIO(); call_command('import_device_pairing_label', str(path), stdout=output)
    assert qr['pop'] not in output.getvalue()
    physical.refresh_from_db(); assert json.loads(original_label(physical)) == qr
    path.write_text(json.dumps({**qr, 'seed': 'never-store-private-signing-keys'}))
    with pytest.raises(CommandError): call_command('import_device_pairing_label', str(path), stdout=output)


def test_standalone_local_provisioning_can_print_without_changing_existing_batch_kits(tmp_path):
    import subprocess, sys
    from pathlib import Path
    folder = tmp_path / 'synthetic-board'
    script = Path(__file__).resolve().parents[3] / 'firmware/factory/create_identity.py'
    result = subprocess.run([sys.executable, str(script), '--output', str(folder), '--hardware-id', 'SYNTHETIC_000002'], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0
    public = json.loads((folder / 'public-enrollment.json').read_text())
    payload = json.loads((folder / 'device-qr.json').read_text())
    assert payload['hardware_id'] == public['hardware_id']
    assert payload['pop'] not in result.stdout + result.stderr
    assert hashlib.sha256(payload['pop'].encode()).hexdigest() == public['provisioning_pop_digest']
    assert Image.open(folder / 'device-qr.png').format == 'PNG'
    assert json.loads((folder / 'factory-private.json').read_text())['pop'] == payload['pop']
