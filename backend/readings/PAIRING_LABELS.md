# Owner pairing-label reprints

The shared universal runtime has an optional private initialization header for
DIY email requests; see docs/devices/PERSONALIZED_DIY_FIRMWARE.md. The boundaries
below describe ORIGINAL FACTORY LABEL retention; factory signing seeds remain
offline. DIY personalization is a separate, explicitly owner-scoped encrypted record.

For factory boards, an optional device-qr.png inside
the owner ZIP is specific to its currently bound board. This changes the previous
public-only storage boundary for BLE LABEL material only. Private Ed25519 signing
seeds, NVS images, Wi-Fi passwords and backend device tokens are never imported.

After backend-confirmed pairing/Wi-Fi setup, the updated app posts its original
six-field device QR to POST /readings/devices/{id}/pairing-label/. The caller must
own the logical device and its plant, the physical board must be currently bound,
enabled and have an active credential, and the original PoP must match its enrolled
SHA-256 digest. Unknown fields (including seed), another hardware ID/name or a wrong
PoP are rejected without echoing input. No identity keys or digests are changed.

The label is authenticated-encrypted with Fernet under a domain-separated key
derived from Django SECRET_KEY. SECRET_KEY_FALLBACKS supports planned key rotation:
retain the old key until labels have been re-imported/rewritten under the new key.
Keep application keys separate from database backups; losing all matching keys
requires the original QR again. Encryption protects a database-only disclosure,
not a compromised running server or a copied email attachment. No plaintext QR or
PoP is exposed in admin/inventory/status responses or logs. Never log request bodies
for this endpoint. Decrypted data is used transiently to render the owner PNG.

An operator can import an existing ORIGINAL JSON file without changing the board:

    python manage.py import_device_pairing_label /protected/device-qr.json

Use a restricted local file, not JSON/PoP in command arguments. This is a separate
operation from public-only enrollment; never use factory-private.json or an NVS
image here. The command validates against the enrolled digest and emits no secrets.
No command in tests contacts production or generates real board identities.

The PNG is black/white at 300 DPI with four quiet-zone modules and no overlaid logo.
Print preferably >=60 mm wide, preserving the border; scan-test before attaching.
The ZIP contains no new credentials and printing does not replace existing labels.
The static QR permits BLE setup but cannot bypass backend binding/ownership checks
or the board's private-key signature. Treat PNGs, ZIPs and printed labels as private.

If no original label exists, DEVICE_LABEL.txt explains recovery; no misleading QR
is created. A corrupt or undecryptable retained record fails closed with HTTP 503.
Existing boards need their original QR re-scanned during setup or explicitly
imported. A blank FACTORY board still needs offline identity/NVS/QR provisioning;
an owner-requested personalized DIY ZIP initializes its identity on first boot.

Migration readings.0013 adds the optional encrypted column; it invents no QR data
and performs no hardware operation. Deploy it before the updated mobile app.
