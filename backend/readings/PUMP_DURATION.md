# Device pump duration

`ReadingDevice.pump_duration_seconds` is an owner-editable integer from 1 to 300.
New devices default to 20 seconds. Migration `readings.0010` gives existing devices
30 seconds, preserving the previous generated-sketch default. Partial updates by
older app clients leave the saved value unchanged. Shared viewers cannot edit it.

App code download and email now deliver the same universal ESP32-C3 source ZIP,
with a private initialization header for an unpaired DIY tile.
`readings.firmware_bundle.build_firmware_bundle`
uses the pump-capable universal generator for all device configurations. The
paired board receives `pump_duration_seconds` via versioned runtime configuration;
changing it no longer requires reflashing. An offline change stays pending until
acknowledged. A personalized DIY sketch initializes its reserved identity on first
boot; factory boards keep their separate offline provisioning process.

Previously installed legacy sketches retain their compiled duration until upgraded.
Their authentication and existing protocol remain supported; they are not generated
by the app anymore. A manual job with an explicit `duration_seconds` uses its own
1-300 second duration. The Schedule watering form defaults to 20 seconds for each
opening. Requests without a duration retain the board fallback behavior.

Updated firmware includes its actual compiled duration in automatic claim requests.
The server validates this optional value and reserves cooldown plus the actual run
time, including when saved settings have changed since the firmware was uploaded.
Older firmware can omit it and retains the previous 30-second safety allowance.
Automatic jobs still do not use the manual task duration field. Existing delivery
retry protection and persistent board cooldown records remain in place.

Deploy the migration and backend before distributing the updated mobile app or
requesting freshly generated code. The existing deployment pipeline applies the
migration automatically. Existing uploaded sketches continue to run their compiled
duration until replaced; no device flash happens automatically.
