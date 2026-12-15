"""Private relationship safety: blocks are owned by the person setting them."""
from datetime import timedelta
import logging

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import Connection, EmailInvitation, UserBlock, UserReport
from .services import ContactError, _lock_pair, _missing, contact_snapshot

logger = logging.getLogger(__name__)


def _known_relationship(actor_id, other_id, connection):
    return connection is not None or UserBlock.objects.filter(
        Q(blocker_id=actor_id, blocked_id=other_id) | Q(blocker_id=other_id, blocked_id=actor_id)
    ).exists()


@transaction.atomic
def block_user(actor, other_id):
    if actor.pk == other_id:
        raise ContactError("self", "You cannot block yourself.")
    low, high = _lock_pair(actor.pk, other_id)
    connection = Connection.objects.select_for_update().filter(user_low_id=low, user_high_id=high).first()
    if not _known_relationship(actor.pk, other_id, connection):
        raise _missing()
    name = ""
    if connection and connection.status == Connection.Status.ACCEPTED:
        name = connection.alias_low if actor.pk == low else connection.alias_high
    UserBlock.objects.get_or_create(blocker=actor, blocked_id=other_id, defaults={"display_name": name})
    if connection:
        from sharing.services import revoke_connection_grants
        revoke_connection_grants(connection)
        connection.delete()
    # Previously queued, unclaimed invitations must not recreate contact requests.
    from django.contrib.auth import get_user_model
    other_email = get_user_model().objects.values_list("email", flat=True).get(pk=other_id)
    EmailInvitation.objects.filter(
        Q(sender=actor, email__iexact=other_email) | Q(sender_id=other_id, email__iexact=actor.email)
    ).update(closed=True)
    return contact_snapshot(actor)


@transaction.atomic
def unblock_user(actor, other_id):
    # Idempotent removal of only our own block must not reveal whether an
    # unrelated account exists or is active.
    if not UserBlock.objects.filter(blocker=actor, blocked_id=other_id).exists():
        return contact_snapshot(actor)
    _lock_pair(actor.pk, other_id)
    UserBlock.objects.filter(blocker=actor, blocked_id=other_id).delete()
    # Contact consent and old sharing grants are never restored by unblocking.
    return contact_snapshot(actor)


@transaction.atomic
def report_user(actor, other_id, *, request_id, reason, description):
    if actor.pk == other_id:
        raise ContactError("self", "You cannot report yourself.")
    low, high = _lock_pair(actor.pk, other_id)
    previous = UserReport.objects.filter(reporter=actor, request_id=request_id).first()
    if previous:
        if (previous.reported_user_id, previous.reason, previous.description) != (other_id, reason, description):
            raise ContactError("invalid", "This report request was already used for different content.", 409)
        return previous
    connection = Connection.objects.filter(user_low_id=low, user_high_id=high, status=Connection.Status.ACCEPTED).first()
    if not _known_relationship(actor.pk, other_id, connection):
        raise _missing()
    now = timezone.now()
    recent = UserReport.objects.filter(reporter=actor, created_at__gte=now - timedelta(days=1))
    if recent.count() >= 10 or recent.filter(created_at__gte=now - timedelta(hours=1)).count() >= 3:
        raise ContactError("throttled", "Too many reports. Please try again later.", 429)
    report = UserReport.objects.create(
        reporter=actor, reported_user_id=other_id, request_id=request_id,
        reason=reason, description=description,
    )

    def dispatch():
        from .report_tasks import deliver_user_report_emails
        try:
            deliver_user_report_emails.apply_async(kwargs={"report_id": str(report.pk)}, retry=False)
        except Exception as error:
            # Beat recovers the committed report if the broker is unavailable.
            logger.warning("User report dispatch failed: report=%s error=%s", report.pk, type(error).__name__)

    transaction.on_commit(dispatch)
    return report
