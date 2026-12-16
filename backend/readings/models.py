from django.conf import settings
from django.db import models
from django.core.validators import MinValueValidator, MaxValueValidator
from django.utils import timezone
import uuid


def _generate_device_key(length: int = 8) -> str:
    import secrets

    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # avoid 0/O/1/I
    return "".join(secrets.choice(alphabet) for _ in range(length))


class AccountSecret(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="readings_secret",
    )
    secret = models.CharField(max_length=64)
    rotated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"AccountSecret<{self.user_id}>"


class ReadingDevice(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="reading_devices",
    )
    plant = models.ForeignKey(
        "plant_instances.PlantInstance",
        on_delete=models.CASCADE,
        related_name="reading_devices",
    )

    # Cached display fields for fast tiles
    plant_name = models.CharField(max_length=255, blank=True)
    plant_location = models.CharField(max_length=255, blank=True)

    device_name = models.CharField(max_length=255)
    is_active = models.BooleanField(default=True)
    device_key = models.CharField(max_length=16, unique=True, editable=False)
    notes = models.TextField(null=True, blank=True)

    interval_hours = models.PositiveSmallIntegerField(default=1)  # 1..24
    # Null retains the behavior of older clients/direct model callers that set hours.
    interval_minutes = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(1440)],
    )
    sensors = models.JSONField(default=dict)  # {temperature, humidity, light, moisture, ...}

    moisture_alert_enabled = models.BooleanField(default=False)
    moisture_alert_threshold = models.FloatField(null=True, blank=True)
    moisture_alert_active = models.BooleanField(default=False)

    send_email_notifications = models.BooleanField(default=False)
    send_push_notifications = models.BooleanField(default=False)

    send_email_watering_notifications = models.BooleanField(default=False)
    send_push_watering_notifications = models.BooleanField(default=False)
    send_email_missing_readings = models.BooleanField(default=False)
    send_push_missing_readings = models.BooleanField(default=False)

    pump_duration_seconds = models.PositiveSmallIntegerField(
        default=20, validators=[MinValueValidator(1), MaxValueValidator(300)],
    )
    pump_included = models.BooleanField(default=False)
    automatic_pump_launch = models.BooleanField(default=False)
    pump_threshold_pct = models.FloatField(null=True, blank=True)

    # Pump summary fields for fast UI display
    last_pump_run_at = models.DateTimeField(null=True, blank=True)
    last_pump_run_source = models.CharField(max_length=16, null=True, blank=True)

    # Reserved before physical execution, including a conservative run allowance.
    pump_cooldown_minutes = models.PositiveSmallIntegerField(default=60)
    pump_safety_until = models.DateTimeField(null=True, blank=True)
    # Last capability advertised by authenticated firmware polling for tasks.
    supports_manual_duration = models.BooleanField(default=False)

    last_read_at = models.DateTimeField(null=True, blank=True)
    latest_snapshot = models.JSONField(null=True, blank=True)
    desired_config_version = models.PositiveIntegerField(default=1, editable=False)

    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-updated_at",)

    def __str__(self):
        return f"{self.device_name} [{self.id}]"

    @property
    def effective_interval_minutes(self):
        return self.interval_minutes if self.interval_minutes is not None else self.interval_hours * 60

    def _cache_plant_display(self):
        try:
            p = self.plant
            self.plant_name = getattr(p, "display_name", f"Plant #{p.pk}") or f"Plant #{p.pk}"
            loc = (
                getattr(p, "location_name", None)
                or getattr(p, "location_label", None)
                or getattr(p, "location_display", None)
                or (getattr(p, "location", None).name if getattr(p, "location", None) else None)
                or getattr(p, "location", None)
            )
            self.plant_location = loc or ""
        except Exception:
            pass

    def save(self, *args, **kwargs):
        if not self.device_key:
            self.device_key = _generate_device_key(8)
        self._cache_plant_display()
        super().save(*args, **kwargs)


class PhysicalDevice(models.Model):
    """Factory public identity, or explicitly personalized owner-only DIY firmware."""

    hardware_id = models.CharField(max_length=64, unique=True)
    bootstrap_public_key = models.CharField(max_length=64, unique=True, null=True, blank=True)
    provisioning_pop_digest = models.CharField(max_length=64, unique=True, null=True, blank=True)
    pairing_label_ciphertext = models.TextField(blank=True, default="", editable=False)
    identity_source = models.CharField(max_length=8, default="factory", choices=[
        ("factory", "Factory"), ("diy", "Personalized DIY firmware"),
    ], editable=False)
    personalization_device = models.OneToOneField(
        ReadingDevice, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="firmware_personalization", editable=False,
    )
    # Factory seeds still NEVER enter Django. DIY seed material is encrypted at
    # rest so the owner can download the same sketch again without identity rotation.
    personalization_ciphertext = models.TextField(blank=True, default="", editable=False)
    serial_number = models.CharField(max_length=80, unique=True, null=True, blank=True)
    manufacturing_batch = models.ForeignKey("ManufacturingBatch", null=True, blank=True,
        on_delete=models.PROTECT, related_name="devices")
    manufacturing_status = models.CharField(max_length=16, default="registered", choices=[
        ("registered", "Registered"), ("programmed", "Programmed"), ("verified", "Verified"),
        ("ready", "Ready for distribution"), ("retired", "Retired"),
    ])
    programmed_at = models.DateTimeField(null=True, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    ready_at = models.DateTimeField(null=True, blank=True)
    activated_at = models.DateTimeField(null=True, blank=True)
    factory_receipt = models.JSONField(default=dict, blank=True)
    hardware_profile = models.CharField(max_length=64)
    hardware_revision = models.CharField(max_length=32)
    logical_device = models.OneToOneField(
        ReadingDevice, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="physical_device",
    )
    disabled = models.BooleanField(default=False)
    binding_generation = models.PositiveIntegerField(default=0)
    firmware_version = models.CharField(max_length=64, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    applied_config_version = models.PositiveIntegerField(default=0)
    config_error = models.CharField(max_length=64, blank=True)
    config_error_version = models.PositiveIntegerField(default=0)
    last_config_sync_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)


class ManufacturingBatch(models.Model):
    code = models.CharField(max_length=32, unique=True)
    operation_id = models.UUIDField(unique=True, default=uuid.uuid4)
    hardware_profile = models.CharField(max_length=64, default="esp32-c3-flovers-v1", choices=[("esp32-c3-flovers-v1", "Flovers ESP32-C3 v1")])
    hardware_revision = models.CharField(max_length=32, default="1", choices=[("1", "Revision 1")])
    firmware_variant = models.CharField(max_length=16, default="sensors", choices=[("sensors", "Sensors"), ("pump", "Sensors + pump")])
    requested_quantity = models.PositiveIntegerField(validators=[MinValueValidator(1), MaxValueValidator(1000)])
    notes = models.TextField(blank=True, max_length=4000)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="manufacturing_batches")

    class Meta:
        permissions = [("operate_manufacturing", "Operate manufacturing inventory and public enrollment")]
        constraints = [models.CheckConstraint(condition=models.Q(requested_quantity__gte=1, requested_quantity__lte=1000), name="iot_batch_quantity_range")]

    def __str__(self):
        return self.code


class ManufacturingEvent(models.Model):
    batch = models.ForeignKey(ManufacturingBatch, on_delete=models.PROTECT, related_name="events")
    device = models.ForeignKey(PhysicalDevice, null=True, blank=True, on_delete=models.PROTECT, related_name="manufacturing_events")
    action = models.CharField(max_length=32)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    detail = models.CharField(max_length=256, blank=True)


class DevicePairingSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    device = models.ForeignKey(ReadingDevice, on_delete=models.CASCADE, related_name="pairing_sessions")
    physical_device = models.ForeignKey(PhysicalDevice, on_delete=models.CASCADE)
    challenge = models.CharField(max_length=64)
    claim_digest = models.CharField(max_length=64)
    binding_generation = models.PositiveIntegerField()
    replaces_hardware_id = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=16, default="pending", choices=[
        ("pending", "Pending"), ("bound", "Bound"), ("confirmed", "Confirmed"), ("cancelled", "Cancelled"),
    ])
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        indexes = [models.Index(fields=["status", "expires_at"], name="iot_pairing_expiry_idx")]


class DeviceCredential(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    physical_device = models.ForeignKey(PhysicalDevice, on_delete=models.CASCADE, related_name="credentials")
    token_digest = models.CharField(max_length=64, unique=True)
    binding_generation = models.PositiveIntegerField()
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["physical_device"], condition=models.Q(revoked_at__isnull=True), name="iot_one_active_credential")]


class MissingReadingNotification(models.Model):
    """One owner notification per channel and uninterrupted missing-reading period."""

    device = models.ForeignKey(ReadingDevice, on_delete=models.CASCADE, related_name="missing_reading_notifications")
    baseline_at = models.DateTimeField()
    channel = models.CharField(max_length=8, choices=[("email", "Email"), ("push", "Push")])
    status = models.CharField(max_length=12, default="pending",
                              choices=[("pending", "Pending"), ("sending", "Sending"),
                                       ("sent", "Sent"), ("skipped", "Skipped")])
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    attempts = models.PositiveIntegerField(default=0)
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    claim_token = models.CharField(max_length=32, blank=True, default="")
    sent_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=1000, blank=True, default="")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["device", "baseline_at", "channel"],
                                               name="readings_missing_period_channel")]
        indexes = [models.Index(fields=["status", "next_attempt_at"], name="readings_missing_retry_idx")]


class PumpTask(models.Model):
    SOURCE_MANUAL = "manual"
    SOURCE_AUTOMATIC = "automatic"

    STATUS_PENDING = "pending"
    STATUS_DELIVERED = "delivered"
    STATUS_EXECUTED = "executed"
    STATUS_CANCELLED = "cancelled"
    STATUS_EXPIRED = "expired"
    STATUS_FAILED = "failed"

    SOURCE_CHOICES = (
        (SOURCE_MANUAL, "Manual"),
        (SOURCE_AUTOMATIC, "Automatic"),
    )

    STATUS_CHOICES = (
        (STATUS_PENDING, "Pending"),
        (STATUS_DELIVERED, "Delivered"),
        (STATUS_EXECUTED, "Executed"),
        (STATUS_CANCELLED, "Cancelled"),
        (STATUS_EXPIRED, "Expired"),
        (STATUS_FAILED, "Failed"),
    )

    device = models.ForeignKey(
        ReadingDevice,
        on_delete=models.CASCADE,
        related_name="pump_tasks",
    )

    source = models.CharField(
        max_length=16,
        choices=SOURCE_CHOICES,
        default=SOURCE_MANUAL,
    )
    status = models.CharField(
        max_length=16,
        choices=STATUS_CHOICES,
        default=STATUS_PENDING,
    )

    requested_at = models.DateTimeField(default=timezone.now)
    # Null preserves firmware-defined duration for legacy/manual and automatic jobs.
    duration_seconds = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(300)],
    )
    delivered_at = models.DateTimeField(null=True, blank=True)
    # A delivery first made to receipt-less firmware must never be replayed
    # after a later firmware upgrade with an empty receipt store.
    delivery_retry_safe = models.BooleanField(default=False)
    executed_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    created_by_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_pump_tasks",
    )

    moisture_at_request = models.FloatField(null=True, blank=True)
    threshold_at_request = models.FloatField(null=True, blank=True)
    error_message = models.TextField(null=True, blank=True)

    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-requested_at",)
        indexes = [
            models.Index(fields=["device", "status", "source"]),
            models.Index(fields=["expires_at"]),
        ]

    def __str__(self):
        return f"PumpTask<{self.id}:{self.device_id}:{self.source}:{self.status}>"

    @property
    def is_open(self):
        return self.status in {
            self.STATUS_PENDING,
            self.STATUS_DELIVERED,
        }


class Reading(models.Model):
    device = models.ForeignKey(
        ReadingDevice,
        on_delete=models.CASCADE,
        related_name="readings",
    )
    timestamp = models.DateTimeField(db_index=True)
    # The hourly bucket is timestamp; ordering uses the actual sensor timestamp.
    observed_at = models.DateTimeField(null=True, blank=True)

    temperature = models.FloatField(null=True, blank=True)
    humidity = models.FloatField(null=True, blank=True)
    light = models.FloatField(null=True, blank=True)
    moisture = models.FloatField(null=True, blank=True)

    class Meta:
        unique_together = (("device", "timestamp"),)
        ordering = ("-timestamp",)

    def __str__(self):
        return f"Reading<{self.device_id}@{self.timestamp.isoformat()}>"
