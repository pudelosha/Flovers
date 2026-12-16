from __future__ import annotations

from django.conf import settings

from core.emailing import send_templated_email
from core.i18n import t

from .firmware_bundle import FILENAME


def _get_user_lang(user) -> str:
    default = getattr(settings, "EMAIL_DEFAULT_LANG", "en") or "en"

    try:
        ps = getattr(user, "profile_settings", None)
        if ps and getattr(ps, "language", None):
            lang = str(ps.language).strip().lower()
            supported = set(getattr(settings, "SUPPORTED_LANGS", [])) or {default}
            return lang if lang in supported else default
    except Exception:
        pass

    return default


def send_device_code_email(*, user, device, bundle: bytes) -> bool:
    if not user.email:
        return False

    lang = _get_user_lang(user)

    intro_line1 = t(
        "readings.device_code.intro_line1",
        lang=lang,
        default='Here is the generated code for device "{device_name}".',
    ).format(device_name=device.device_name)

    intro_line2 = t(
        "readings.device_code.intro_line2",
        lang=lang,
        default="The DIY ZIP contains this device's identity, key and QR. Upload the complete sketch by USB; first boot initializes NVS. Then pair via BLE to enter Wi-Fi. No separate registration is needed.",
    )

    return send_templated_email(
        to_email=user.email,
        subject_key="readings.device_code.subject",
        template_name="readings/device_code",
        lang=lang,
        context={
            "user": user,
            "device": device,
            "device_name": device.device_name,
            "plant_name": device.plant_name,
            "intro_line1": intro_line1,
            "intro_line2": intro_line2,
            "label_hint": t("readings.device_code.label_hint", lang=lang),
        },
        attachments=[
            {
                "filename": FILENAME,
                "content": bundle,
                "mimetype": "application/zip",
            }
        ],
    )
