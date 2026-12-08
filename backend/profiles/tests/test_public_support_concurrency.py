"""PostgreSQL CI must enforce the last allowance across independent sessions."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.db import close_old_connections, connection

from profiles.public_support import reserve_public_support_message

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.skipif(
    connection.vendor != "postgresql", reason="Public support concurrency requires PostgreSQL row locks")]


@pytest.mark.parametrize("scope", ["sender", "inbox"])
def test_only_one_parallel_submission_can_take_the_last_allowance(scope):
    if scope == "sender":
        assert all(reserve_public_support_message("same@example.test") for _ in range(4))
    else:
        assert all(reserve_public_support_message(f"initial-{i}@example.test") for i in range(49))
    barrier = Barrier(6)

    def reserve(index):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            email = "same@example.test" if scope == "sender" else f"parallel-{index}@example.test"
            return reserve_public_support_message(email)
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(reserve, range(6)))
    assert outcomes.count(True) == 1
    assert outcomes.count(False) == 5
