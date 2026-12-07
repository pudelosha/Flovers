"""The production-wide admission limit needs separate PostgreSQL sessions."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from django.db import close_old_connections, connection

from plant_recognition.errors import RecognitionError
from plant_recognition.runner import recognition_slot

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.skipif(
    connection.vendor != "postgresql", reason="Recognition admission requires PostgreSQL advisory locks")]


def test_parallel_requests_cannot_start_a_second_recognition_worker():
    acquired, release = Event(), Event()

    def owner():
        close_old_connections()
        try:
            with recognition_slot():
                acquired.set()
                assert release.wait(timeout=10)
                # Failure must release the slot too, not just successful inference.
                raise ValueError("synthetic inference failure")
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=1) as pool:
        running = pool.submit(owner)
        try:
            assert acquired.wait(timeout=10)
            with pytest.raises(RecognitionError) as error:
                with recognition_slot():
                    pytest.fail("A second image worker was admitted")
            assert error.value.get_codes() == "recognition_busy"
        finally:
            release.set()
        with pytest.raises(ValueError, match="synthetic inference failure"):
            running.result(timeout=10)
    with recognition_slot():
        pass
