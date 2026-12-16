"""Universal USB sources, with an optional original owner-only pairing label."""
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from django.conf import settings
from rest_framework.exceptions import APIException
from django.views.decorators.debug import sensitive_variables

from .universal_codegen import generate_universal_firmware, personalize_firmware
from .firmware_personalization import personalization_for

FILENAME = "flovers-universal-esp32c3.zip"


@sensitive_variables()
def build_firmware_bundle(device=None) -> bytes:
    # One shared pump-capable implementation; activation stays runtime-controlled.
    # DIY delivery includes initial owner-scoped identity, never account/Wi-Fi credentials.
    try:
        files = generate_universal_firmware(
            base_url=settings.SITE_URL,
            pump_included=True,
            tls_ca_cert=getattr(settings, "IOT_TLS_CA_CERT", "") or None,
        )
    except ValueError as error:
        raise FirmwareUnavailable() from error
    support = Path(__file__).with_name("firmware")
    physical, personalization = personalization_for(device) if device is not None else (None, None)
    if personalization is not None:
        files = personalize_firmware(files, personalization)
    files = {f"flovers_universal/{name}": contents for name, contents in files.items()}
    files["UPLOAD.md"] = (support / "UPLOAD.md").read_text(encoding="utf-8")
    files["build.json"] = (support / "build.json").read_text(encoding="utf-8")
    if device is not None:
        from .pairing_labels import original_label, render_label_png
        payload = original_label(physical) if physical else None
        if payload:
            files["device-qr.png"] = render_label_png(payload)
            files["DEVICE_LABEL.txt"] = (
                f"Original pairing label for hardware {physical.hardware_id}.\n"
                "Print device-qr.png on white paper, preferably at least 60 mm wide.\n"
                "Keep the white border; do not crop or stretch it. Scan-test before attaching.\n"
                "This image contains the BLE setup proof of possession. Keep this ZIP and\n"
                "label private; do not publish or share them with untrusted people.\n"
                "It contains no account password, backend device token or Wi-Fi password.\n"
                "A personalized DIY sketch contains its board signing identity; protect the whole ZIP.\n"
                "Requesting this ZIP does not change board identity or pairing.\n"
            )
        else:
            files["DEVICE_LABEL.txt"] = (
                "No original pairing label is retained for this device.\n"
                "No substitute QR was generated and no board identity was changed.\n"
                "For a blank board, complete initial identity provisioning first.\n"
                "For an existing board, use its original QR during pairing or Wi-Fi\n"
                "reconfiguration in the updated app, or have an operator import the\n"
                "original device-qr.json with import_device_pairing_label. Then request\n"
                "the ZIP again. A PoP digest cannot reconstruct a lost QR secret.\n"
            )
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for name, contents in sorted(files.items()):
            # Stable bytes across requests, suitable for download/email comparison.
            info = ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, contents if isinstance(contents, bytes) else contents.encode("utf-8"))
    return output.getvalue()


class FirmwareUnavailable(APIException):
    status_code = 503
    default_detail = "Universal firmware is temporarily unavailable."
