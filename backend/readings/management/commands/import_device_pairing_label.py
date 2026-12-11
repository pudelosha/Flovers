"""Import an existing printable QR, never a factory signing seed or NVS image."""
import json
from pathlib import Path
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from rest_framework.exceptions import ValidationError
from readings.models import PhysicalDevice
from readings.pairing_labels import retain_label


class Command(BaseCommand):
    help = "Encrypt and retain an original device-qr.json for owner firmware ZIP reprints."

    def add_arguments(self, parser):
        parser.add_argument("record")

    @transaction.atomic
    def handle(self, *args, **options):
        try:
            path = Path(options["record"])
            if path.stat().st_size > 2048:
                raise ValueError()
            payload = json.loads(path.read_text(encoding="utf-8"))
            physical = PhysicalDevice.objects.select_for_update().get(hardware_id=payload["hardware_id"], disabled=False)
            retain_label(physical, payload)
        except (OSError, ValueError, KeyError, TypeError, PhysicalDevice.DoesNotExist, ValidationError):
            raise CommandError("Invalid original pairing label; no identity or label was changed.") from None
        self.stdout.write("Original label retained encrypted. Board identity unchanged.")
