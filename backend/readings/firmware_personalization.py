"""Owner-scoped DIY initialization, separate from offline factory provisioning.

Email is a credential delivery channel: the private attachment programs ONE board.
Never include account credentials, an operational device token or Wi-Fi settings.
"""
import base64
import hashlib
import hmac
import json
import re
import secrets

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.conf import settings
from django.db import transaction
from django.views.decorators.debug import sensitive_variables
from rest_framework.exceptions import APIException

from .models import PhysicalDevice, ReadingDevice
from .pairing_labels import canonical_label, original_label, retain_label
from .provisioning import Conflict


class PersonalizationUnavailable(APIException):
    status_code = 503
    default_detail = "Device firmware personalization is unavailable. No identity was replaced."


@sensitive_variables()
def personalization_cipher():
    return MultiFernet([Fernet(base64.urlsafe_b64encode(hmac.new(
        key.encode(), b"flovers/diy-firmware/v1", hashlib.sha256,
    ).digest())) for key in [settings.SECRET_KEY, *getattr(settings, "SECRET_KEY_FALLBACKS", [])]])


@sensitive_variables()
@transaction.atomic
def personalization_for(device):
    # Match the pairing lock order. Repeated/concurrent requests reuse one identity.
    device = ReadingDevice.objects.select_for_update(of=("self",)).select_related("user", "plant").get(pk=device.pk)
    if not device.user.is_active or device.plant.user_id != device.user_id:
        raise Conflict("Device ownership is unavailable.")
    current = PhysicalDevice.objects.select_for_update().filter(logical_device=device).first()
    if current and current.disabled:
        raise Conflict("The board is unavailable. No identity was replaced.")
    if current and current.identity_source == "factory":
        return current, None  # A factory board must keep its separately provisioned identity.
    physical = current or PhysicalDevice.objects.select_for_update().filter(personalization_device=device).first()
    if physical is None:
        private = Ed25519PrivateKey.generate()
        pop = secrets.token_urlsafe(32)
        hardware_id = "DIY-" + secrets.token_hex(16).upper()
        record = {
            "hardware_id": hardware_id, "hardware_profile": "esp32-c3-flovers-v1", "hardware_revision": "1",
            "seed": private.private_bytes_raw().hex(), "pop": pop,
            "device_id": device.pk, "device_key": device.device_key,
        }
        physical = PhysicalDevice.objects.create(
            hardware_id=hardware_id, hardware_profile=record["hardware_profile"], hardware_revision="1",
            bootstrap_public_key=base64.b64encode(private.public_key().public_bytes_raw()).decode(),
            provisioning_pop_digest=hashlib.sha256(pop.encode()).hexdigest(),
            identity_source="diy", personalization_device=device,
            personalization_ciphertext=personalization_cipher().encrypt(
                json.dumps(record, sort_keys=True, separators=(",", ":")).encode()).decode(),
        )
        retain_label(physical, {"version": 1, "type": "flovers-device", "hardware_id": hardware_id,
                               "name": "FLOVERS_" + hardware_id[-8:], "transport": "ble", "pop": pop})
    if (physical.disabled or physical.identity_source != "diy" or physical.personalization_device_id != device.pk or
            physical.logical_device_id not in {None, device.pk} or physical.manufacturing_batch_id):
        raise Conflict("The personalized board is unavailable. No identity was replaced.")
    try:
        record = json.loads(personalization_cipher().decrypt(physical.personalization_ciphertext.encode()))
        private = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(record["seed"]))
        label = json.loads(original_label(physical))
        if (set(record) != {"hardware_id", "hardware_profile", "hardware_revision", "seed", "pop", "device_id", "device_key"} or
                not re.fullmatch(r"[0-9a-f]{64}", record["seed"]) or
                type(record["device_id"]) is not int or record["device_id"] != device.pk or
                record["device_key"] != device.device_key or record["hardware_id"] != physical.hardware_id or
                record["hardware_profile"] != physical.hardware_profile or physical.hardware_profile != "esp32-c3-flovers-v1" or
                record["hardware_revision"] != physical.hardware_revision or physical.hardware_revision != "1" or
                not hmac.compare_digest(base64.b64encode(private.public_key().public_bytes_raw()).decode(), physical.bootstrap_public_key) or
                not hmac.compare_digest(record["pop"], label["pop"])):
            raise ValueError()
        canonical_label(physical, label)
    except (InvalidToken, ValueError, TypeError, KeyError):
        raise PersonalizationUnavailable() from None
    return physical, record
