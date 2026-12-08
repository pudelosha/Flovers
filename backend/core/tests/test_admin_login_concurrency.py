"""PostgreSQL CI verifies that worker sessions share the final admin allowance."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.db import close_old_connections, connection
from django.test import RequestFactory
from django.urls import resolve, reverse

from core.admin_security import AdminLoginThrottleMiddleware

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.skipif(
    connection.vendor != "postgresql", reason="Admin login concurrency requires PostgreSQL row locks")]


@pytest.mark.parametrize("scope", ["identity", "ip"])
def test_only_one_worker_can_take_the_last_admin_login_allowance(scope):
    middleware = AdminLoginThrottleMiddleware(lambda request: None)
    barrier = Barrier(6)

    def attempt(index):
        identity = "same@example.test" if scope == "identity" else f"synthetic-{index}@example.test"
        ip = f"192.0.2.{index+1}" if scope == "identity" else "192.0.2.1"
        request = RequestFactory().post(reverse("admin:login"), {"username": identity}, REMOTE_ADDR=ip)
        request.resolver_match = resolve(reverse("admin:login"))
        return middleware.process_view(request, request.resolver_match.func, (), {})

    for i in range(9 if scope == "identity" else 19):
        assert attempt(i) is None

    def parallel(index):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            result = attempt(index+30)
            return 200 if result is None else result.status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=6) as pool:
        statuses = list(pool.map(parallel, range(6)))
    assert statuses.count(200) == 1
    assert statuses.count(429) == 5
