"""Recoverable owner label, never a signing key. Never log raw QR material."""
import base64
import hashlib
import hmac
from io import BytesIO
import json
import re

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings
from django.views.decorators.debug import sensitive_variables
import qrcode
from rest_framework.exceptions import APIException, ValidationError


class PairingLabelUnavailable(APIException):
    status_code = 503
    default_detail = "The original pairing label could not be read. Import the original label again."


@sensitive_variables()
def canonical_label(physical, payload):
    fields = {"version", "type", "hardware_id", "name", "transport", "pop"}
    if (not isinstance(payload, dict) or set(payload) != fields or
            type(payload["version"]) is not int or payload["version"] != 1 or
            payload["type"] != "flovers-device" or payload["transport"] != "ble" or
            payload["hardware_id"] != physical.hardware_id or
            payload["name"] != "FLOVERS_" + physical.hardware_id[-8:] or
            not isinstance(payload["pop"], str) or not re.fullmatch(r"[A-Za-z0-9_-]{32,64}", payload["pop"]) or
            not hmac.compare_digest(hashlib.sha256(payload["pop"].encode()).hexdigest(), physical.provisioning_pop_digest or "")):
        raise ValidationError("Invalid original pairing label.")
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


@sensitive_variables()
def label_cipher():
    # Domain-separated from Django signing and JWT keys. Fallbacks allow planned
    # SECRET_KEY rotation without losing existing labels; keep these keys secure.
    keys = [settings.SECRET_KEY, *getattr(settings, "SECRET_KEY_FALLBACKS", [])]
    return MultiFernet([Fernet(base64.urlsafe_b64encode(hmac.new(
        key.encode(), b"flovers/pairing-label/v1", hashlib.sha256,
    ).digest())) for key in keys])


@sensitive_variables()
def retain_label(physical, payload):
    encoded = canonical_label(physical, payload)
    cipher = label_cipher()
    if physical.pairing_label_ciphertext:
        try:
            if hmac.compare_digest(cipher.decrypt(physical.pairing_label_ciphertext.encode()), encoded.encode()):
                return
        except InvalidToken:
            pass  # A verified original can repair a lost encryption-key copy.
    physical.pairing_label_ciphertext = cipher.encrypt(encoded.encode()).decode()
    physical.save(update_fields=["pairing_label_ciphertext"])


@sensitive_variables()
def original_label(physical):
    if not physical.pairing_label_ciphertext:
        return None
    try:
        payload = json.loads(label_cipher().decrypt(physical.pairing_label_ciphertext.encode()))
        return canonical_label(physical, payload)
    except (InvalidToken, ValueError, UnicodeError, ValidationError):
        raise PairingLabelUnavailable() from None


@sensitive_variables()
def render_label_png(payload):
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=12, border=4)
    qr.add_data(payload, optimize=0)
    qr.make(fit=True)
    output = BytesIO()
    qr.make_image(fill_color="black", back_color="white").convert("RGB").save(output, format="PNG", dpi=(300, 300))
    return output.getvalue()
