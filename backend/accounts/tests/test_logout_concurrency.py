"""PostgreSQL CI verifies idempotent revocation from independent workers."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.skipif(
    connection.vendor != "postgresql", reason="Logout concurrency requires PostgreSQL row locks")]


def test_parallel_logout_revokes_once_and_all_subsequent_refreshes_fail():
    user = get_user_model().objects.create_user(email="concurrent-logout@example.test", password="Synthetic-password!", is_active=True)
    refresh = str(RefreshToken.for_user(user))
    barrier = Barrier(6)

    def revoke(_):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return APIClient().post(reverse("logout"), {"refresh": refresh}, format="json").status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(revoke, range(6)))
    assert outcomes == [204]*6
    assert BlacklistedToken.objects.count() == 1
    assert APIClient().post(reverse("token-refresh"), {"refresh": refresh}, format="json").status_code == 401
