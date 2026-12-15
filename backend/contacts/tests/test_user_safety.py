from datetime import timedelta
from uuid import uuid4
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.test import Client, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from contacts.models import Connection, UserBlock, UserReport
from contacts.report_tasks import cleanup_closed_user_reports, deliver_user_report_emails
from locations.models import Location
from plant_instances.models import PlantInstance
from sharing.models import PlantShare
from sharing.permissions import active_shares

pytestmark = pytest.mark.django_db


def connect(people):
    response = people.a.post("/contacts/invitations/", {"identifier": people.recipient.email}, format="json")
    invitation = response.json()["data"]["invitations"][0]["id"]
    assert people.b.post(f"/contacts/invitations/{invitation}/accept/", {}, format="json").status_code == 200
    return Connection.objects.get()


def shared_plants(people, connection):
    plants = []
    for owner, viewer in ((people.owner, people.recipient), (people.recipient, people.owner)):
        room = Location.objects.create(user=owner, name="Synthetic room", category="indoor")
        plant = PlantInstance.objects.create(user=owner, location=room, display_name="Synthetic fern")
        PlantShare.objects.create(plant=plant, recipient=viewer, connection=connection)
        plants.append(plant)
    return plants


def report_payload(**changes):
    return {"request_id": str(uuid4()), "reason": "sexual", "description": "A shared plant contains an inappropriate photo.", **changes}


def test_block_is_distinct_from_delete_and_revokes_both_directions(people):
    connection = connect(people)
    plants = shared_plants(people, connection)
    result = people.a.post(f"/contacts/{people.recipient.pk}/block/", {}, format="json")
    assert result.status_code == 200
    assert result.json()["data"]["contacts"] == []
    assert result.json()["data"]["blocked_contacts"][0]["id"] == str(people.recipient.pk)
    assert not Connection.objects.exists() and not PlantShare.objects.exists()
    assert PlantInstance.objects.filter(pk__in=[p.pk for p in plants]).count() == 2
    assert people.b.get("/contacts/").json()["data"]["blocked_contacts"] == []
    assert people.a.get(f"/plant-instances/{plants[1].pk}/").status_code == 404
    assert people.b.get(f"/plant-instances/{plants[0].pk}/").status_code == 404
    assert people.a.post(f"/contacts/{people.recipient.pk}/block/", {}, format="json").status_code == 200
    assert UserBlock.objects.count() == 1


def test_plain_contact_deletion_does_not_create_a_block(people):
    connect(people)
    assert people.a.delete(f"/contacts/{people.recipient.pk}/").status_code == 200
    assert not UserBlock.objects.exists()
    assert people.b.post("/contacts/invitations/", {"identifier": people.owner.email}, format="json").status_code == 201


def test_reinviting_unblocks_only_sender_and_requires_fresh_acceptance(people):
    plants = shared_plants(people, connect(people))
    people.a.post(f"/contacts/{people.recipient.pk}/block/", {}, format="json")
    result = people.a.post("/contacts/invitations/", {"identifier": people.recipient.email}, format="json")
    assert result.status_code == 201
    assert not UserBlock.objects.exists()
    invitation = result.json()["data"]["invitations"][0]["id"]
    assert result.json()["data"]["contacts"] == []
    assert not PlantShare.objects.exists()
    assert people.b.post(f"/contacts/invitations/{invitation}/accept/", {}, format="json").status_code == 200
    assert len(people.a.get("/contacts/").json()["data"]["contacts"]) == 1
    assert not PlantShare.objects.exists()
    assert people.b.get(f"/plant-instances/{plants[0].pk}/").status_code == 404


def test_mutual_blocks_can_be_withdrawn_by_each_person_inviting_again(people):
    connect(people)
    people.a.post(f"/contacts/{people.recipient.pk}/block/", {}, format="json")
    assert people.b.post(f"/contacts/{people.owner.pk}/block/", {}, format="json").status_code == 200
    assert UserBlock.objects.count() == 2
    result = people.a.post("/contacts/invitations/", {"identifier": people.recipient.email}, format="json")
    assert result.status_code == 409 and result.json()["code"] == "invitationUnavailable"
    assert result.json()["data"]["blocked_contacts"] == []
    assert not UserBlock.objects.filter(blocker=people.owner).exists()
    assert UserBlock.objects.filter(blocker=people.recipient, blocked=people.owner).exists()
    assert not Connection.objects.exists()
    assert people.a.delete(f"/contacts/{people.recipient.pk}/block/").status_code == 200
    assert UserBlock.objects.filter(blocker=people.recipient).exists()
    result = people.b.post("/contacts/invitations/", {"identifier": people.owner.email}, format="json")
    assert result.status_code == 201 and not UserBlock.objects.exists()
    invitation = result.json()["data"]["invitations"][0]["id"]
    assert people.a.post(f"/contacts/invitations/{invitation}/accept/", {}, format="json").status_code == 200


def test_defensive_access_checks_reject_stale_grants_and_invitations(people):
    connection = connect(people)
    shared_plants(people, connection)
    UserBlock.objects.create(blocker=people.owner, blocked=people.recipient)
    assert not active_shares().exists()
    assert people.a.get("/contacts/").json()["data"]["contacts"] == []
    assert people.b.post(f"/contacts/invitations/{connection.pk}/accept/", {}, format="json").status_code == 404


@pytest.mark.parametrize("method,path", [("post", "block"), ("delete", "block"), ("post", "reports")])
def test_safety_endpoints_require_login(people, method, path):
    response = getattr(APIClient(), method)(f"/contacts/{people.recipient.pk}/{path}/", report_payload(), format="json")
    assert response.status_code == 401


def test_strangers_cannot_report_or_block_arbitrary_accounts(people):
    assert people.c.post(f"/contacts/{people.recipient.pk}/block/", {}, format="json").status_code == 404
    assert people.c.post(f"/contacts/{people.recipient.pk}/reports/", report_payload(), format="json").status_code == 404
    assert not UserBlock.objects.exists() and not UserReport.objects.exists()


def test_unblock_does_not_reveal_stranger_or_inactive_accounts(people):
    original = UserBlock.objects.create(blocker=people.owner, blocked=people.recipient)
    missing_id = max(people.owner.pk, people.recipient.pk, people.outsider.pk, people.inactive.pk) + 1000
    responses = [people.c.delete(f"/contacts/{target}/block/") for target in (
        people.recipient.pk, people.inactive.pk, missing_id,
    )]
    assert [response.status_code for response in responses] == [200, 200, 200]
    assert responses[0].json() == responses[1].json() == responses[2].json()
    assert UserBlock.objects.filter(pk=original.pk).exists()


def test_repeated_unblock_removes_only_the_callers_block(people):
    UserBlock.objects.create(blocker=people.owner, blocked=people.recipient)
    other = UserBlock.objects.create(blocker=people.recipient, blocked=people.owner)
    first = people.a.delete(f"/contacts/{people.recipient.pk}/block/")
    repeated = people.a.delete(f"/contacts/{people.recipient.pk}/block/")
    assert first.status_code == repeated.status_code == 200
    assert first.json() == repeated.json()
    assert not UserBlock.objects.filter(blocker=people.owner).exists()
    assert UserBlock.objects.filter(pk=other.pk).exists()


@override_settings(SUPPORT_INBOX_EMAIL="operator@example.test")
def test_report_is_private_idempotent_and_notifies_only_operator(people, mailoutbox, django_capture_on_commit_callbacks):
    connect(people)
    payload = report_payload(to_email="attacker@example.test")
    with django_capture_on_commit_callbacks(execute=True):
        result = people.a.post(f"/contacts/{people.recipient.pk}/reports/", payload, format="json")
    assert result.status_code == 201
    assert result.json()["data"]["status"] == "received"
    assert len(mailoutbox) == 1 and mailoutbox[0].to == ["operator@example.test"]
    assert payload["description"] in mailoutbox[0].body
    assert "/admin/contacts/userreport/" in mailoutbox[0].body
    assert mailoutbox[0].content_subtype == "plain"
    with django_capture_on_commit_callbacks(execute=True):
        retry = people.a.post(f"/contacts/{people.recipient.pk}/reports/", payload, format="json")
    assert retry.json()["data"]["id"] == result.json()["data"]["id"]
    assert UserReport.objects.count() == 1 and len(mailoutbox) == 1
    assert people.b.get(f"/contacts/{people.owner.pk}/reports/").status_code == 405


@pytest.mark.parametrize("change", [{"reason": "invented"}, {"description": "short"}, {"description": "x" * 2001}, {"request_id": "invalid"}])
def test_invalid_reports_are_rejected_without_notification(people, change, mailoutbox):
    connect(people)
    assert people.a.post(f"/contacts/{people.recipient.pk}/reports/", report_payload(**change), format="json").status_code == 400
    assert not UserReport.objects.exists() and not mailoutbox


def test_report_survives_contact_removal_and_can_be_submitted_after_block(people):
    connect(people)
    people.a.post(f"/contacts/{people.recipient.pk}/block/", {}, format="json")
    assert people.a.post(f"/contacts/{people.recipient.pk}/reports/", report_payload(), format="json").status_code == 201
    people.a.delete(f"/contacts/{people.recipient.pk}/block/")
    assert UserReport.objects.count() == 1


def test_report_id_cannot_be_reused_for_changed_complaint(people):
    connect(people)
    payload = report_payload()
    people.a.post(f"/contacts/{people.recipient.pk}/reports/", payload, format="json")
    payload["description"] = "A different complaint reusing the previous request identifier."
    assert people.a.post(f"/contacts/{people.recipient.pk}/reports/", payload, format="json").status_code == 409
    assert UserReport.objects.count() == 1


def test_report_budget_is_enforced_in_database(people):
    connect(people)
    for _ in range(3):
        assert people.a.post(f"/contacts/{people.recipient.pk}/reports/", report_payload(), format="json").status_code == 201
    assert people.a.post(f"/contacts/{people.recipient.pk}/reports/", report_payload(), format="json").status_code == 429
    assert UserReport.objects.count() == 3


def test_smtp_failure_is_retried_without_losing_report(people, django_capture_on_commit_callbacks, mailoutbox):
    connect(people)
    with patch("contacts.report_tasks.EmailMessage.send", side_effect=OSError("Synthetic SMTP outage")):
        with django_capture_on_commit_callbacks(execute=True):
            response = people.a.post(f"/contacts/{people.recipient.pk}/reports/", report_payload(), format="json")
    assert response.status_code == 201
    report = UserReport.objects.get()
    assert report.email_status == "pending" and report.email_attempts == 1
    assert report.email_last_error == "OSError" and not mailoutbox
    UserReport.objects.filter(pk=report.pk).update(email_next_attempt_at=timezone.now() - timedelta(seconds=1))
    deliver_user_report_emails()
    report.refresh_from_db()
    assert report.email_status == "sent" and report.email_attempts == 2 and len(mailoutbox) == 1
    deliver_user_report_emails()
    assert len(mailoutbox) == 1


def test_expired_delivery_lease_is_recovered(people, mailoutbox):
    connect(people)
    people.a.post(f"/contacts/{people.recipient.pk}/reports/", report_payload(), format="json")
    UserReport.objects.update(email_status="sending", email_lease_expires_at=timezone.now() - timedelta(seconds=1), email_claim_token="old")
    deliver_user_report_emails()
    assert UserReport.objects.get().email_status == "sent" and len(mailoutbox) == 1


def test_admin_is_staff_only_and_escapes_complaint(people):
    connect(people)
    people.a.post(f"/contacts/{people.recipient.pk}/reports/", report_payload(description="<script>alert(1)</script> inappropriate image"), format="json")
    report = UserReport.objects.get()
    client = Client()
    client.force_login(people.owner)
    assert client.get(f"/admin/contacts/userreport/{report.pk}/change/").status_code == 302
    staff = get_user_model().objects.create_user(email="moderator@example.test", password="synthetic", is_active=True, is_staff=True, is_superuser=True)
    client.force_login(staff)
    response = client.get(f"/admin/contacts/userreport/{report.pk}/change/")
    assert response.status_code == 200
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in response.content.decode()


def test_closed_reports_are_removed_after_retention_period(people):
    connect(people)
    people.a.post(f"/contacts/{people.recipient.pk}/reports/", report_payload(), format="json")
    report = UserReport.objects.get()
    UserReport.objects.filter(pk=report.pk).update(created_at=timezone.now() - timedelta(days=100))
    cleanup_closed_user_reports()
    assert UserReport.objects.filter(pk=report.pk).exists()
    UserReport.objects.filter(pk=report.pk).update(status="resolved", closed_at=timezone.now() - timedelta(days=91))
    cleanup_closed_user_reports()
    assert not UserReport.objects.filter(pk=report.pk).exists()


def test_broker_failure_keeps_committed_report_for_beat(people, django_capture_on_commit_callbacks, mailoutbox):
    connect(people)
    with patch.object(deliver_user_report_emails, "apply_async", side_effect=ConnectionError("Synthetic broker outage")):
        with django_capture_on_commit_callbacks(execute=True):
            response = people.a.post(f"/contacts/{people.recipient.pk}/reports/", report_payload(), format="json")
    assert response.status_code == 201 and UserReport.objects.get().email_status == "pending"
    deliver_user_report_emails()
    assert UserReport.objects.get().email_status == "sent" and len(mailoutbox) == 1


def test_failed_mail_has_bounded_retries_and_admin_can_retry(people, django_capture_on_commit_callbacks, mailoutbox):
    from contacts.admin import UserReportAdmin
    from django.contrib.admin.sites import site
    connect(people)
    with patch("contacts.report_tasks.EmailMessage.send", side_effect=OSError("Synthetic SMTP outage")) as smtp:
        with django_capture_on_commit_callbacks(execute=True):
            people.a.post(f"/contacts/{people.recipient.pk}/reports/", report_payload(), format="json")
        for _ in range(5):
            UserReport.objects.update(email_next_attempt_at=timezone.now() - timedelta(seconds=1))
            deliver_user_report_emails()
        deliver_user_report_emails()
        assert smtp.call_count == 6 and UserReport.objects.get().email_status == "failed"
    moderator = UserReportAdmin(UserReport, site)
    moderator.retry_notification(None, UserReport.objects.all())
    deliver_user_report_emails()
    assert UserReport.objects.get().email_status == "sent" and len(mailoutbox) == 1
    moderator.mark_reviewing(None, UserReport.objects.all())
    assert UserReport.objects.get().status == "reviewing" and UserReport.objects.get().closed_at is None
    moderator.resolve_reports(None, UserReport.objects.all())
    assert UserReport.objects.get().closed_at is not None


def test_account_deletion_unlinks_reports_without_losing_moderation_history(people):
    connect(people)
    people.a.post(f"/contacts/{people.recipient.pk}/reports/", report_payload(), format="json")
    people.a.post(f"/contacts/{people.recipient.pk}/block/", {}, format="json")
    people.owner.delete()
    report = UserReport.objects.get()
    assert report.reporter_id is None and report.reported_user_id == people.recipient.pk
    assert not UserBlock.objects.exists()
    people.recipient.delete()
    report.refresh_from_db()
    assert report.reported_user_id is None and report.description


def test_delivery_and_cleanup_are_registered_and_scheduled(settings):
    from app.celery import celery_app
    celery_app.autodiscover_tasks(force=True)
    assert celery_app.tasks["contacts.report_tasks.deliver_user_report_emails"] is not None
    assert celery_app.tasks["contacts.report_tasks.cleanup_closed_user_reports"] is not None
    scheduled = {entry["task"] for entry in settings.CELERY_BEAT_SCHEDULE.values()}
    assert "contacts.report_tasks.deliver_user_report_emails" in scheduled
    assert "contacts.report_tasks.cleanup_closed_user_reports" in scheduled
