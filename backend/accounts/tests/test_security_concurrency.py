"""Required on the PostgreSQL CI lane; SQLite cannot verify row-lock semantics."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection

from accounts.email_changes import confirm_email_change, InvalidEmailChange, make_confirmation_token, start_email_change
from accounts.security import reserve_account_email

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.skipif(
    connection.vendor != "postgresql", reason="Concurrent account security requires PostgreSQL row locks")]


def test_concurrent_requests_cannot_send_multiple_account_emails():
    barrier = Barrier(6)

    def reserve(_):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return reserve_account_email("concurrent@example.test")
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(reserve, range(6)))
    assert outcomes.count(True) == 1
    assert outcomes.count(False) == 5


def test_confirmation_is_consumed_once_under_parallel_requests():
    User = get_user_model()
    user = User.objects.create_user(email="original@example.test", password="synthetic-password", is_active=True)
    change = start_email_change(user.pk, "confirmed@example.test", "synthetic-password")
    token = make_confirmation_token(change)
    barrier = Barrier(2)

    def confirm(_):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            try:
                confirm_email_change(token)
                return "confirmed"
            except InvalidEmailChange:
                return "invalid"
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(confirm, range(2)))
    assert sorted(outcomes) == ["confirmed", "invalid"]
    user.refresh_from_db()
    assert user.email == "confirmed@example.test"
