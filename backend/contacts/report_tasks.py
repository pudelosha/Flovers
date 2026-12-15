"""Durable operator notifications; SMTP never runs in the reporting request."""
from datetime import timedelta
import logging
from uuid import uuid4

from celery import shared_task
from django.conf import settings
from django.core.mail import EmailMessage
from django.db.models import F, Q
from django.urls import reverse
from django.utils import timezone

from .models import UserReport

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 6


def _due(now):
    return Q(email_status="pending", email_next_attempt_at__lte=now) | Q(email_status="sending", email_lease_expires_at__lte=now)


def _identity(user):
    return f"FL-{user.flovers_id.hex.upper()}" if user is not None else "Deleted account"


@shared_task(ignore_result=True)
def deliver_user_report_emails(report_id=None):
    rows = UserReport.objects.filter(_due(timezone.now())).order_by("email_next_attempt_at", "pk")
    if report_id is not None:
        rows = rows.filter(pk=report_id)
    for pk in list(rows.values_list("pk", flat=True)[:50]):
        token = uuid4().hex
        now = timezone.now()
        eligible = UserReport.objects.filter(pk=pk).filter(_due(now))
        eligible.filter(email_attempts__gte=MAX_ATTEMPTS).update(email_status="failed", email_claim_token="", email_lease_expires_at=None)
        if not eligible.filter(email_attempts__lt=MAX_ATTEMPTS).update(
            email_status="sending", email_claim_token=token, email_attempts=F("email_attempts") + 1,
            email_lease_expires_at=now + timedelta(minutes=15),
        ):
            continue
        report = UserReport.objects.select_related("reporter", "reported_user").filter(pk=pk, email_claim_token=token).first()
        if report is None:  # Staff may have removed the report after it was claimed.
            continue
        claimed = UserReport.objects.filter(pk=pk, email_status="sending", email_claim_token=token)
        try:
            recipient = getattr(settings, "SUPPORT_INBOX_EMAIL", "")
            if not recipient:
                raise ValueError("Support inbox is not configured")
            admin_url = getattr(settings, "PUBLIC_API_BASE_URL", "https://api.flovers.app").rstrip("/") + reverse("admin:contacts_userreport_change", args=[report.pk])
            body = "\n".join([
                f"User report: {report.pk}", f"Created: {report.created_at.isoformat()}",
                f"Reporter: {_identity(report.reporter)}", f"Reported user: {_identity(report.reported_user)}",
                f"Reason: {report.get_reason_display()}", "", report.description,
                "", f"Review in Django Admin: {admin_url}",
            ])
            accepted = EmailMessage(subject=f"[Flovers] User report {report.pk}", body=body,
                from_email=settings.DEFAULT_FROM_EMAIL, to=[recipient]).send(fail_silently=False)
            if accepted != 1:
                raise RuntimeError("Mail provider did not accept the report notification")
            claimed.update(email_status="sent", email_sent_at=timezone.now(), email_claim_token="", email_lease_expires_at=None, email_last_error="")
        except Exception as error:
            claimed.update(email_status="failed" if report.email_attempts >= MAX_ATTEMPTS else "pending",
                email_next_attempt_at=timezone.now() + timedelta(seconds=min(60 * 2 ** (report.email_attempts - 1), 3600)),
                email_claim_token="", email_lease_expires_at=None, email_last_error=type(error).__name__[:80])
            logger.warning("User report notification failed: report=%s error=%s", pk, type(error).__name__)


@shared_task(ignore_result=True)
def cleanup_closed_user_reports():
    UserReport.objects.filter(status__in=["resolved", "dismissed"], closed_at__lt=timezone.now() - timedelta(days=90)).delete()
