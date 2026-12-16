# Personalized DIY firmware delivery

## Owner flow

1. Add a device in Readings and select its plant.
2. From that device's Device Setup / Advanced section, request code by email (or
   use the owner-only ZIP download). The backend reserves a unique DIY identity
   for that logical device and enrolls its public key. Repeated requests reuse it.
3. Extract the complete ZIP and upload the sketch by USB to one ESP32-C3, using
   UPLOAD.md and build.json. Keep FloversPersonalization.h with the sketch. No
   separate NVS programming or operator enrollment is necessary for this flow.
4. First boot initializes only a missing factory identity record. It never erases
   NVS or overwrites another/malformed identity, Wi-Fi, binding or pump history.
5. In Device Setup > Pair device, scan the included device-qr.png and provide
   2.4 GHz Wi-Fi credentials over authenticated BLE during its five-minute window.
6. Wait for backend-confirmed pairing and configuration acknowledgement. Change
   reading interval, sensor and pump settings using Save & sync. The online board
   polls approximately once a minute; offline changes remain pending.

The device ID/key in the header identify the existing tile; they are not account
authentication. No account secret, Wi-Fi password or active backend device token
is emailed. First-boot code cannot send readings or enable watering before secure
pairing and valid runtime configuration. Pairing disables automatic watering.

## Credential custody and limits

The DIY attachment contains the initial Ed25519 signing seed and BLE proof of
possession. It is a PRIVATE, single-board artifact, not a publicly reusable sketch.
A copied artifact can clone the software identity: never flash it to two boards,
publish it, attach it to bug reports or commit it to Git. Requesting the ZIP again
does not invalidate previous copies. A leaked ZIP requires explicit revocation
and a separately prepared replacement; it is not repaired by another email.

Only the device/plant owner can request the attachment. The backend reserves its
DIY identity to that device in both pairing start and completion; possession of
the QR/seed cannot claim a different user's tile. Deleting the tile leaves the
reserved identity unusable; it is not made available to another account. Firmware
also checks the prepopulated device ID/key before accepting a binding.

For reproducible re-downloads Django stores the DIY initialization JSON encrypted
under a domain-separated Fernet key derived from SECRET_KEY. Keep matching
SECRET_KEY_FALLBACKS during rotation. A database-only disclosure does not reveal
the seed; compromise of the running server, application keys, mailbox or extracted
ZIP can. Ciphertext/identity inconsistencies fail closed without replacement.
Normal serializers, status, admin and inventory exports do not include it. Never
log ZIP bodies, generated headers or decrypted personalization.

## Factory boards and upgrades

Offline factory/batch provisioning remains unchanged. Factory imports accept only
public identities and receipts; factory signing seeds stay off the backend. A
currently bound factory board receives the generic runtime and its original label
when retained, never a DIY identity/header. Email does not recover a lost factory
signing seed or fabricate a substitute QR.

An old DIY sketch with no factory identity can be upgraded with a personalized
ZIP while preserving legacy safety records. Inspect its actual partition layout
before changing to the 3 MB application partition. Never erase all flash as a
routine upgrade. If a board already has another identity, use its matching
firmware/QR and pair it first; do not overwrite that identity.

This is source delivery and USB flashing, not firmware delivery over BLE or OTA.
No code in this feature contacts physical hardware, sends real mail in tests or
actuates pumps. Compilation and host tests do not establish physical BLE, sensor,
relay or installation safety; verify the complete flow on the intended board.

Migration readings.0014 adds only optional fields, with existing identities marked
factory by default. It neither generates identities nor modifies existing bindings.
After issuing DIY ZIPs, do not drop these fields or roll back to pairing code that
ignores DIY reservations: that removes their owner/device scope. Disable/revoke
affected DIY identities before any separately approved incompatible rollback.
