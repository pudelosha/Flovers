from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.db import connection

from contacts.models import Connection, UserBlock, UserReport
from contacts.safety import block_user, report_user
from contacts.services import ContactError
from contacts.report_tasks import deliver_user_report_emails
from contacts.tests.test_concurrency import concurrent
from contacts.tests.test_user_safety import connect, shared_plants
from sharing.models import PlantShare
from sharing.services import SharingError, update_sharing

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.skipif(connection.vendor != "postgresql", reason="PostgreSQL row-lock semantics required")]


def test_opposite_blocks_serialize_without_losing_either_persons_decision(people):
    connect(people)
    concurrent(lambda: block_user(get_user_model().objects.get(pk=people.owner.pk), people.recipient.pk),
               lambda: block_user(get_user_model().objects.get(pk=people.recipient.pk), people.owner.pk))
    assert UserBlock.objects.count() == 2 and not Connection.objects.exists()


def test_block_racing_a_share_cannot_leave_live_access(people):
    plants = shared_plants(people, connect(people))

    def share():
        try:
            update_sharing(people.owner, [{"plant_id": plants[0].pk, "expected_revision": 0,
                "recipients": [{"contact_id": people.recipient.pk, "can_complete_tasks": False, "ends_on": None}]}])
        except SharingError:
            pass

    concurrent(lambda: block_user(people.owner, people.recipient.pk), share)
    assert not Connection.objects.exists() and not PlantShare.objects.exists()


def test_concurrent_reports_cannot_exceed_sender_budget(people):
    connect(people)
    for _ in range(2):
        report_user(people.owner, people.recipient.pk, request_id=uuid4(), reason="other", description="Synthetic safety report.")

    def submit():
        try:
            report_user(people.owner, people.recipient.pk, request_id=uuid4(), reason="other", description="Concurrent safety report.")
            return "received"
        except ContactError as error:
            return str(error.detail["code"])

    assert sorted(concurrent(submit, submit)) == ["received", "throttled"]
    assert UserReport.objects.count() == 3


def test_two_workers_claim_one_report_notification(people, monkeypatch):
    connect(people)
    report = UserReport.objects.create(reporter=people.owner, reported_user=people.recipient, request_id=uuid4(), reason="other", description="Synthetic delivery race.")
    sent = []
    monkeypatch.setattr("contacts.report_tasks.EmailMessage.send", lambda *a, **k: sent.append(True) or 1)
    concurrent(lambda: deliver_user_report_emails(str(report.pk)), lambda: deliver_user_report_emails(str(report.pk)))
    report.refresh_from_db()
    assert report.email_status == "sent" and len(sent) == 1
